"""Offline compiler for a trusted, B-locked snapshot. No model or I/O."""

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlsplit

VERSION = "1.0.0"
SKILL = "516284d5bab58361bfdfed3cc96cee3e837d4c44"
LABEL = {"video": "视频", "image": "图片", "audio": "音频"}
CAMERA = {"fixed": "固定机位", "push": "缓推", "pull": "缓拉", "pan": "平移"}
CUT = {"cut": "直切", "continue": "连续", "end": "结束"}


class Blocked(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def digest(value):
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def locked_digest(data):
    # Profile is an execution input, separate from the approved creative snapshot.
    body = {
        k: v for k, v in data.items() if k not in ("capability_profile", "approval_ref")
    }
    body["approval_ref"] = {
        k: v for k, v in data["approval_ref"].items() if k != "snapshot_sha256"
    }
    return digest(body)


def utc(text):
    t = datetime.fromisoformat(text)
    require(t.tzinfo is not None, "时间须带时区")
    return t.astimezone(timezone.utc)


def text(value):
    require(
        isinstance(value, str)
        and value.strip()
        and value.isprintable()
        and not any(x in value for x in ("@", "＠")),
        "文本为空、跨行或含未绑定引用",
    )
    return value


def identifier(value):
    require(re.fullmatch("[a-zA-Z0-9_-]+", text(value)), "标识格式不符")
    return value


def strings(values):
    require(
        isinstance(values, list)
        and all(isinstance(x, str) and x.strip() for x in values),
        "须使用文本列表",
    )
    return values


def check_approval(data):
    approval = data["approval_ref"]
    require(
        approval["reviewer"] == "B"
        and approval["state"] == "locked"
        and identifier(approval["id"]),
        "须由 B 审核锁定",
    )
    identifier(approval["project_id"])
    for key in ("concept_id", "concept_revision", "brief_ver", "asset_ver"):
        require(data[key] and data[key] == approval[key], "审批版本错误 " + key)
    require(type(data["duration_ms"]) is int and data["duration_ms"] > 0, "时长无效")
    require(isinstance(data["scenes"], list) and data["scenes"], "缺少分镜")
    return approval


def bind_manifest(data, approval, now):
    assets = {}
    counts = dict.fromkeys(LABEL, 0)
    refs = []
    require(isinstance(data["asset_manifest"], list), "素材清单须按实际输入顺序排列")
    for a in data["asset_manifest"]:
        key = identifier(a["asset_id"])
        kind = a["type"]
        require(key not in assets and kind in LABEL, "重复引用或媒介不支持")
        require(
            a["project_id"] == approval["project_id"]
            and a["asset_ver"] == data["asset_ver"]
            and a["version"],
            "跨项目或素材版本错误",
        )
        require(
            a["source"] == "project"
            and a["authorized"] is True
            and utc(a["expires_at"]) > now,
            "第三方分析原片、撤权或过期",
        )
        uses = strings(a["allowed_uses"])
        require("reference" in uses and "output" in uses, "素材须有引用与出片权限")
        require(type(a["duration_ms"]) is int and a["duration_ms"] > 0, "缺少合法时长")
        text(a["summary"])
        text(a["format"])
        counts[kind] += 1
        token = f"@{LABEL[kind]}{counts[kind]}"
        assets[key] = (a, token)
        refs.append(
            dict(
                token=token,
                asset_id=key,
                version=a["version"],
                purpose="已有音轨" if kind == "audio" else "出片画面",
                scene_ids=[],
            )
        )
    return assets, refs


def resolve(assets, usage, key, scene_id, length, kinds):
    require(key in assets, "无法解析素材引用")
    a, token = assets[key]
    require(a["type"] in kinds and length <= a["duration_ms"], "媒介用途或可用时长不符")
    usage[key].append(scene_id)
    return a, token


def compact(value):
    return "".join(
        ch for ch in unicodedata.normalize("NFKC", value).casefold() if ch.isalnum()
    )


def compile_scenes(data, approval, assets, refs):
    lines = []
    usage = {r["asset_id"]: r["scene_ids"] for r in refs}
    restrictions = approval["constraints"]
    reveal = approval.get("reveal")
    cover = approval.get("cover_text", "")
    if cover:
        require(
            text(cover) in strings(approval["approved_cover_text"]), "封面文案未批准"
        )
        lines.append("封面文字仅用「" + cover + "」")
    else:
        lines.append("封面不加文字")
    if reveal is not None:
        terms = [compact(t) for t in strings(reveal["terms"])]
        require(
            terms
            and all(terms)
            and type(reveal["at_ms"]) is int
            and 0 <= reveal["at_ms"] < data["duration_ms"],
            "揭晓限制无效",
        )
        require(not any(t in compact(cover) for t in terms), "封面提前揭晓")
        lines.append(
            f"封面及 {reveal['at_ms']} ms 前不得揭晓答案，禁止添加旁白或提示字幕"
        )
    cursor = 0
    seen = set()
    revealed = False
    for s in data["scenes"]:
        sid = identifier(s["scene_id"])
        require(
            sid not in seen
            and s.get("concept_id", data["concept_id"]) == data["concept_id"],
            "镜头重复或创意不符",
        )
        seen.add(sid)
        start, end = s["start_ms"], s["end_ms"]
        require(
            type(start) is int
            and type(end) is int
            and cursor == start < end <= data["duration_ms"],
            "时间区间断裂、重叠或越界",
        )
        cursor = end
        a, visual = resolve(
            assets, usage, s["asset_id"], sid, end - start, ("image", "video")
        )
        require(s["preserve_geometry"] is True, "禁止改变真实几何")
        require(
            s["camera_intent"] in CAMERA
            and s["transition"] in CUT
            and (s["transition"] == "end") == (end == data["duration_ms"]),
            "冲突镜头命令或转场",
        )
        event = identifier(s["event"])
        fact = data["approved_fact_refs"].get(event)
        require(
            fact
            and fact["asset_id"] == s["asset_id"]
            and fact["scene_id"] == sid
            and fact["approved"] is True,
            "事件没有对应已批事实",
        )
        description = text(fact["description"])
        intent = text(s["viewer_intent"])
        caption = s["allowed_text"]
        require(
            caption == "" or text(caption) in strings(fact["captions"]), "字幕未批准"
        )
        ids = strings(s["constraint_ids"])
        require(
            ids == fact["constraint_ids"] and all(k in restrictions for k in ids),
            "限制被移除或无法解析",
        )
        rules = [text(restrictions[k]) for k in ids]
        audio = s["audio"]
        if audio == "silent":
            sound = "静音"
        elif audio == "source_sync":
            require(
                a["type"] == "video"
                and a.get("has_audio") is True
                and "source_sync" in a["allowed_uses"],
                "缺同步原声或许可",
            )
            sound = "保留该视频同步原声"
        else:
            track, binding = resolve(assets, usage, audio, sid, end - start, ("audio",))
            require("soundtrack" in track["allowed_uses"], "已有音轨未获配乐授权")
            sound = "仅用已有音轨 " + binding
        if reveal:
            if event == reveal["event"]:
                require(start == reveal["at_ms"], "关键事件时间改变")
                revealed = True
            if start < reveal["at_ms"]:
                require(
                    not any(
                        t in compact(v)
                        for t in terms
                        for v in [caption, description, a["summary"], intent, *rules]
                    ),
                    "画面、说明或字幕提前揭晓",
                )
        subtitle = "字幕仅用「" + caption + "」" if caption else "无字幕"
        lines.append(
            " ｜ ".join(
                [
                    f"[{start},{end}) ms {sid}",
                    visual,
                    description,
                    "观看意图 " + intent,
                    CAMERA[s["camera_intent"]],
                    CUT[s["transition"]],
                    sound,
                    subtitle,
                    "保持真实几何",
                    *rules,
                ]
            )
        )
    require(
        cursor == data["duration_ms"] and (not reveal or revealed), "时长或关键事件缺失"
    )
    require(all(usage.values()), "存在未使用的素材输入")
    return "\n".join(lines)


def profile_warning(profile, data, now):
    if not profile:
        return "尚无人工核实的供应商能力档案"
    try:
        if set(profile) != {
            "vendor",
            "surface",
            "model_version",
            "docs_url",
            "verified_at",
            "verified",
            "types",
            "formats",
            "limits",
        }:
            return "能力档案字段待复核"
        if not all(text(profile[k]) for k in ("vendor", "surface", "model_version")):
            return "缺少平台信息"
        docs = urlsplit(profile["docs_url"])
        if not (
            profile["verified"] is True
            and docs.scheme == "https"
            and docs.hostname
            and utc(profile["verified_at"]) <= now
        ):
            return "能力或核验来源待确认"
        types = strings(profile["types"])
        formats = profile["formats"]
        limits = profile["limits"]
        if set(limits) != {"max_inputs", "max_duration_ms", "audio_modes"}:
            return "存在尚未核实的能力约束"
        assets = data["asset_manifest"]
        for key, value in (
            ("max_inputs", len(assets)),
            ("max_duration_ms", data["duration_ms"]),
        ):
            if type(limits[key]) is not int or limits[key] < value:
                return "输入数量或时长超出已核范围"
        for a in assets:
            if a["type"] not in types or a["format"] not in strings(formats[a["type"]]):
                return "输入媒介或格式未经确认"
        for scene in data["scenes"]:
            mode = (
                scene["audio"]
                if scene["audio"] in ("silent", "source_sync")
                else "soundtrack"
            )
            if mode not in strings(limits["audio_modes"]):
                return "音轨处理能力待核"
        return ""
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return "能力档案不完整"


def compile_prompt(data, *, now=None):
    """Return text and evidence only. Caller supplies trusted records, never arbitrary model JSON."""
    out = dict(
        state="blocked",
        concept_revision=None,
        adapter_ver=VERSION,
        skill_commit=SKILL,
        prompt_text="",
        reference_map=[],
        checks=[],
        warnings=[],
        fallback_reason="",
        input_digest="",
    )
    try:
        now = now or datetime.now(timezone.utc)
        out["input_digest"] = digest(data)
        out["concept_revision"] = data.get("concept_revision")
        approval = check_approval(data)
        out["checks"].append("B 审批版本")
        assets, refs = bind_manifest(data, approval, now)
        out["checks"].append("项目、授权和版本")
        prompt = compile_scenes(data, approval, assets, refs)
        out["checks"].append("区间、事实、限制和音画引用")
        require(approval["snapshot_sha256"] == locked_digest(data), "与锁定创意不一致")
        out["checks"].append("锁稿摘要")
        warning = profile_warning(data.get("capability_profile"), data, now)
        if warning:
            out["warnings"].append(warning)
        else:
            out["checks"].append("人工能力档案")
        out.update(
            state="draft" if warning else "ready",
            prompt_text=prompt,
            reference_map=refs,
            fallback_reason=warning,
        )
    except Blocked as e:
        out["fallback_reason"] = "返回审批流程 · " + str(e)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        out["fallback_reason"] = "返回审批流程 · 输入字段缺失或格式无效"
    return out
