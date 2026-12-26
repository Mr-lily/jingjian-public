# 把锁定创意转成可核对的分镜文字

入口是本地 Python 函数 `compile_prompt(request)`。它只读文字、版本和授权元数据，不读取视频、不访问网址、不调用模型。浏览器评审台与本模块不直接交换数据：评审台导出的 JSON 是人的观感记录，不是编译输入。

## 试一份自己的输入

从[水车样例](../prototype/prompt_adapter/fixtures/C01.json)看完整结构，另用私有目录保存你的资料。命令在 `prototype/prompt_adapter` 下运行：

```sh
python -X utf8 -B compile_file.py path/to/your-input.json
```

可读原始 request 对象，或像样例一样用 `{"request": …, "old_prompt": …}` 包装。编译器不会参考旧提示词；它只在盲评中作为对照。结果从标准输出返回，输入文件不变。退出码：0 = 已输出 draft 或 ready；2 = 创意被阻断或输入文件无效。

| 字段 | 要表达什么 |
| --- | --- |
| `concept_id / concept_revision / brief_ver / asset_ver / duration_ms` | 指定创意、稿本和素材版本；时长用整数毫秒。 |
| `approval_ref` | B 的 locked 审批、项目编号、对应版本、封面与揭晓限制、锁稿摘要。 |
| `scenes` | 按原顺序连续覆盖全部时长。每镜指定时间、素材、动作、拍法、声音、字幕与限制。 |
| `approved_fact_refs` | 把核准的描述、字幕和限制绑定到实际镜头与素材；未批内容不能临时加进去。 |
| `asset_manifest` | 输入素材的真实顺序、项目、版本、类型、使用权、时长与有效期；本模块只接收清单，不接收媒体。 |
| `capability_profile` | 可为空。如存在，应是人工核实的供应商、入口、模型版本、资料来源、核验时间、格式和限制。不是密钥，也不会被用作网络请求。 |

在自己的 Python 程序里也可以直接运行：

```python
import json
from pathlib import Path
from prompt_adapter import compile_prompt

fixture = json.loads(Path("fixtures/C01.json").read_text(encoding="utf-8"))
result = compile_prompt(fixture["request"])
print(result["state"])
print(result["prompt_text"])
```

## 怎样用结果

- `blocked`：审批、项目、版本、素材使用权或镜头约束未通过。提示词与素材映射为空；把原因退回审核者，不要绕过锁稿。
- `draft`：可以看分镜；供应商能力缺失、未核或超限，不能当成可执行任务。
- `ready`：本次输入通过**离线**检查。仍未请求服务、生成视频、扣费或发布；不要据此推断供应商一定支持对应指令。
- `reference_map` 记录每个编号对应的素材与镜头；`checks / warnings / fallback_reason` 解释判断。素材编号是内部约定，不代表任何第三方接口的传参格式。

**锁稿摘要不是审批人身份认证。** 真实系统应从自己的可信审批记录以及当前素材授权表读入，不应相信用户随手填的“已审批”字段。修改创意需要重新审批；不要为了消除 blocked 而给改过的输入自行重算摘要。示例不包含真实的审批凭证或供应商能力证明。

## 如果你有自己的模型或视频服务

本版本只提供上述 Python 函数的数据接口，**没有已部署的采样、模型或渲染 HTTP API**。将来接入时，供应商凭据只保存在自己的服务端；编译器无需也不应接收密钥。你负责人工确认、素材权限、供应商实际能力与费用审批，在结果合规后另行提交模型任务。不接这些服务，两个离线工具也可以独立使用。
