# 模型服务商清单（共 51 家）

olaagent 内置 51 家大脑服务商预设，Python 与 Node 版共用同一份注册表（`olaagent/providers.json`）。龙虾能接的，这里基本都能接；不在清单里的任意 OpenAI 兼容接口，选「OpenAI 兼容自定义」填地址即可。

## 怎么选

```bash
olaagent setup            # 向导选服务商，可输关键词搜索（如 groq、混元、本地）
olaagent models list      # 分组看全部服务商
olaagent models list groq # 按关键词找
olaagent models scan      # 探测当前服务商 + 全部本地服务是否在线
olaagent config set provider=groq   # 直接切换（接口和默认模型自动同步）
olaagent models fallbacks add qwen:qwen-plus  # 跨服务商备用链，主模型挂了自动切
```

Key 两种填法：向导里粘贴（只存本机 config.json），或设环境变量（下表 env 列），程序会自动读。备用链跨服务商时优先用对应环境变量。

协议说明：`openai` = OpenAI 兼容 /chat/completions；`anthropic` = Claude 原生 Messages 协议；`gemini` = Gemini 原生 generateContent；`ollama` = 本地 Ollama；`cloud` = 需云厂商签名/OAuth，原生直连未内置（见备注）。

## 国内（16 家）

| 服务商 | id | 接口地址 | 推荐模型 | Key 环境变量 | 协议 | 申请 Key | 备注 |
|---|---|---|---|---|---|---|---|
| DeepSeek | `deepseek` | `https://api.deepseek.com` | deepseek-chat、deepseek-reasoner | `DEEPSEEK_API_KEY` | openai | [申请](https://platform.deepseek.com/api_keys) |  |
| 通义千问 | `qwen` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | qwen-plus、qwen-max、qwen-turbo | `DASHSCOPE_API_KEY` | openai | [申请](https://bailian.console.aliyun.com/) | 阿里云百炼 |
| Kimi（Moonshot） | `kimi` | `https://api.moonshot.cn/v1` | moonshot-v1-8k、moonshot-v1-32k、kimi-k2-0711-preview | `MOONSHOT_API_KEY` | openai | [申请](https://platform.moonshot.cn/console/api-keys) | 月之暗面 |
| 智谱 GLM | `zhipu` | `https://open.bigmodel.cn/api/paas/v4` | glm-4-flash、glm-4-plus、glm-4-air | `ZHIPUAI_API_KEY` | openai | [申请](https://open.bigmodel.cn/usercenter/apikeys) | glm-4-flash 免费 |
| SiliconFlow 硅基流动 | `siliconflow` | `https://api.siliconflow.cn/v1` | deepseek-ai/DeepSeek-V3、Qwen/Qwen2.5-72B-Instruct、Pro/deepseek-ai/DeepSeek-R1 | `SILICONFLOW_API_KEY` | openai | [申请](https://cloud.siliconflow.cn/account/ak) | 开源模型聚合 |
| 火山引擎（豆包） | `volcengine` | `https://ark.cn-beijing.volces.com/api/v3` | doubao-1-5-pro-32k-250115、doubao-1-5-lite-32k-250115、deepseek-v3-250324 | `ARK_API_KEY` | openai | [申请](https://console.volcengine.com/ark) | 也可填方舟接入点 ep- 开头 |
| 百度千帆（文心） | `baidu` | `https://qianfan.baidubce.com/v2` | ernie-4.5-turbo-128k、ernie-4.0-8k、deepseek-v3 | `QIANFAN_API_KEY` | openai | [申请](https://console.bce.baidu.com/qianfan/ais/console/applicationConsole/application) |  |
| 腾讯混元 | `tencent` | `https://api.hunyuan.cloud.tencent.com/v1` | hunyuan-turbo、hunyuan-lite、hunyuan-pro | `HUNYUAN_API_KEY` | openai | [申请](https://console.cloud.tencent.com/hunyuan) | TokenHub 创建 Key |
| 讯飞星火 | `xfyun` | `https://spark-api-open.xf-yun.com/v1` | generalv3.5、4.0Ultra、lite | `SPARK_API_KEY` | openai | [申请](https://xinghuo.xfyun.cn/sparkapi) | Key 填控制台 APIPassword，lite 免费 |
| MiniMax | `minimax` | `https://api.minimax.chat/v1` | MiniMax-Text-01、abab6.5s-chat、MiniMax-M1 | `MINIMAX_API_KEY` | openai | [申请](https://platform.minimaxi.com/user-center/basic-information/interface-key) |  |
| 阶跃星辰 StepFun | `stepfun` | `https://api.stepfun.com/v1` | step-2-16k、step-1-8k、step-1o-turbo-vision | `STEPFUN_API_KEY` | openai | [申请](https://platform.stepfun.com/interface-key) |  |
| 零一万物 Yi | `yi` | `https://api.lingyiwanwu.com/v1` | yi-lightning、yi-large、yi-medium | `YI_API_KEY` | openai | [申请](https://platform.lingyiwanwu.com/apikeys) |  |
| 百川智能 | `baichuan` | `https://api.baichuan-ai.com/v1` | Baichuan4、Baichuan3-Turbo、Baichuan4-Turbo | `BAICHUAN_API_KEY` | openai | [申请](https://platform.baichuan-ai.com/console/apikey) |  |
| 商汤日日新 SenseNova | `sensetime` | `https://api.sensenova.cn/v1` | SenseNova-V6.5-Pro、SenseNova-V6.5-Turbo、SenseChat-5 | `SENSENOVA_API_KEY` | openai | [申请](https://platform.sensenova.cn/) | Token Plan 用 token.sensenova.cn/v1，可改 base_url |
| 昆仑万维天工 | `kunlun` | `https://model-platform.tiangong.cn/v1` | SkyChat-Mega、SkyChat-3.0 | `TIANGONG_API_KEY` | openai | [申请](https://model-platform.tiangong.cn/) | 天工开放平台，接口路径以平台文档为准，可改 base_url |
| 魔搭 ModelScope | `modelscope` | `https://api-inference.modelscope.cn/v1` | Qwen/Qwen2.5-72B-Instruct、deepseek-ai/DeepSeek-V3、Qwen/Qwen2.5-Coder-32B-Instruct | `MODELSCOPE_API_KEY` | openai | [申请](https://modelscope.cn/my/myaccesstoken) | 阿里魔搭推理 API，有免费额度 |

## 国际（25 家）

| 服务商 | id | 接口地址 | 推荐模型 | Key 环境变量 | 协议 | 申请 Key | 备注 |
|---|---|---|---|---|---|---|---|
| OpenAI | `openai` | `https://api.openai.com/v1` | gpt-4o-mini、gpt-4o、gpt-4.1-mini | `OPENAI_API_KEY` | openai | [申请](https://platform.openai.com/api-keys) |  |
| Claude（Anthropic） | `claude` | `https://api.anthropic.com` | claude-sonnet-4-5、claude-3-5-haiku-latest、claude-opus-4-1 | `ANTHROPIC_API_KEY` | anthropic | [申请](https://console.anthropic.com/settings/keys) | 原生 Messages 协议 |
| Gemini（Google） | `gemini` | `https://generativelanguage.googleapis.com/v1beta` | gemini-2.5-flash、gemini-2.5-pro、gemini-2.0-flash | `GEMINI_API_KEY` | gemini | [申请](https://aistudio.google.com/apikey) | 原生 generateContent 协议 |
| OpenRouter | `openrouter` | `https://openrouter.ai/api/v1` | deepseek/deepseek-chat-v3-0324、openai/gpt-4o-mini、anthropic/claude-sonnet-4.5 | `OPENROUTER_API_KEY` | openai | [申请](https://openrouter.ai/keys) | 一个 Key 用很多家模型 |
| Moonshot 国际版 | `moonshot-intl` | `https://api.moonshot.ai/v1` | kimi-k2-0711-preview、moonshot-v1-8k | `MOONSHOT_API_KEY` | openai | [申请](https://platform.moonshot.ai/console/api-keys) | Kimi 海外站 |
| 智谱国际 z.ai | `zai` | `https://api.z.ai/api/paas/v4` | glm-4.5、glm-4.5-air、glm-4.5-flash | `ZAI_API_KEY` | openai | [申请](https://z.ai/manage-apikey/apikey-list) | GLM 海外站 |
| DeepSeek 海外 | `deepseek-intl` | `https://api.deepseek.com/v1` | deepseek-chat、deepseek-reasoner | `DEEPSEEK_API_KEY` | openai | [申请](https://platform.deepseek.com/api_keys) | 与国内同接口，/v1 路径 |
| xAI Grok | `xai` | `https://api.x.ai/v1` | grok-3、grok-3-mini、grok-4 | `XAI_API_KEY` | openai | [申请](https://console.x.ai/) |  |
| Groq | `groq` | `https://api.groq.com/openai/v1` | llama-3.3-70b-versatile、llama-3.1-8b-instant、openai/gpt-oss-120b | `GROQ_API_KEY` | openai | [申请](https://console.groq.com/keys) | 速度极快，有免费层 |
| Cerebras | `cerebras` | `https://api.cerebras.ai/v1` | llama-3.3-70b、llama3.1-8b、qwen-3-32b | `CEREBRAS_API_KEY` | openai | [申请](https://cloud.cerebras.ai/) | 速度极快，有免费层 |
| Mistral AI | `mistral` | `https://api.mistral.ai/v1` | mistral-large-latest、mistral-small-latest、codestral-latest | `MISTRAL_API_KEY` | openai | [申请](https://console.mistral.ai/api-keys) |  |
| Together AI | `together` | `https://api.together.xyz/v1` | meta-llama/Llama-3.3-70B-Instruct-Turbo、deepseek-ai/DeepSeek-V3、Qwen/Qwen2.5-72B-Instruct-Turbo | `TOGETHER_API_KEY` | openai | [申请](https://api.together.ai/settings/api-keys) | 开源模型聚合 |
| Fireworks AI | `fireworks` | `https://api.fireworks.ai/inference/v1` | accounts/fireworks/models/llama-v3p3-70b-instruct、accounts/fireworks/models/deepseek-v3、accounts/fireworks/models/qwen2p5-72b-instruct | `FIREWORKS_API_KEY` | openai | [申请](https://fireworks.ai/account/api-keys) |  |
| Perplexity | `perplexity` | `https://api.perplexity.ai` | sonar、sonar-pro、sonar-reasoning | `PERPLEXITY_API_KEY` | openai | [申请](https://www.perplexity.ai/settings/api) | 带联网搜索的回答 |
| Cohere | `cohere` | `https://api.cohere.ai/compatibility/v1` | command-a-03-2025、command-r-plus、command-r | `COHERE_API_KEY` | openai | [申请](https://dashboard.cohere.com/api-keys) | OpenAI 兼容层 |
| AI21 Labs | `ai21` | `https://api.ai21.com/studio/v1` | jamba-large、jamba-mini | `AI21_API_KEY` | openai | [申请](https://studio.ai21.com/account/api-key) |  |
| Replicate | `replicate` | `https://api.replicate.com/v1` | meta/meta-llama-3-70b-instruct、deepseek-ai/deepseek-r1 | `REPLICATE_API_TOKEN` | openai | [申请](https://replicate.com/account/api-tokens) | OpenAI 兼容端点 |
| Hugging Face | `huggingface` | `https://router.huggingface.co/v1` | meta-llama/Llama-3.3-70B-Instruct、Qwen/Qwen2.5-72B-Instruct、deepseek-ai/DeepSeek-V3-0324 | `HF_TOKEN` | openai | [申请](https://huggingface.co/settings/tokens) | 推理路由，有免费额度 |
| NVIDIA NIM | `nvidia` | `https://integrate.api.nvidia.com/v1` | meta/llama-3.3-70b-instruct、deepseek-ai/deepseek-r1、qwen/qwen2.5-coder-32b-instruct | `NVIDIA_API_KEY` | openai | [申请](https://build.nvidia.com/) | 有免费额度 |
| SambaNova | `sambanova` | `https://api.sambanova.ai/v1` | Meta-Llama-3.3-70B-Instruct、DeepSeek-R1、Qwen2.5-72B-Instruct | `SAMBANOVA_API_KEY` | openai | [申请](https://cloud.sambanova.ai/apis) | 有免费层 |
| Hyperbolic | `hyperbolic` | `https://api.hyperbolic.xyz/v1` | meta-llama/Llama-3.3-70B-Instruct、deepseek-ai/DeepSeek-V3、Qwen/QwQ-32B | `HYPERBOLIC_API_KEY` | openai | [申请](https://app.hyperbolic.xyz/settings) |  |
| Novita AI | `novita` | `https://api.novita.ai/v3/openai` | meta-llama/llama-3.3-70b-instruct、deepseek/deepseek-v3-0324、qwen/qwen2.5-72b-instruct | `NOVITA_API_KEY` | openai | [申请](https://novita.ai/settings/key-management) |  |
| Lepton AI | `lepton` | `https://api.lepton.ai/api/v1` | llama3-3-70b、deepseek-r1、qwen2-5-72b | `LEPTON_API_KEY` | openai | [申请](https://dashboard.lepton.ai/) | 已被 NVIDIA 收购，端点以控制台为准 |
| DeepInfra | `deepinfra` | `https://api.deepinfra.com/v1/openai` | meta-llama/Llama-3.3-70B-Instruct、deepseek-ai/DeepSeek-V3、Qwen/Qwen2.5-72B-Instruct | `DEEPINFRA_API_KEY` | openai | [申请](https://deepinfra.com/dash/api_keys) | 开源模型便宜 |
| GitHub Models | `github-models` | `https://models.github.ai/inference` | openai/gpt-4o-mini、meta/Llama-3.3-70B-Instruct、deepseek/DeepSeek-V3-0324 | `GITHUB_TOKEN` | openai | [申请](https://github.com/settings/tokens) | 用 GitHub Token，有免费额度 |

## 本地/自托管（6 家）

| 服务商 | id | 接口地址 | 推荐模型 | Key 环境变量 | 协议 | 申请 Key | 备注 |
|---|---|---|---|---|---|---|---|
| Ollama 本地 | `ollama` | `http://127.0.0.1:11434/v1` | llama3.1、qwen2.5、deepseek-r1 | 不需要 | ollama | [申请](https://ollama.com/download) | 本地运行不要 Key，先 ollama pull 模型 |
| LM Studio 本地 | `lmstudio` | `http://127.0.0.1:1234/v1` | local-model | 不需要 | openai | [申请](https://lmstudio.ai/) | 先在 LM Studio 里启动本地服务器 |
| vLLM 自托管 | `vllm` | `http://127.0.0.1:8000/v1` | local-model | 不需要 | openai | [申请](https://docs.vllm.ai/) | 模型名填 vLLM 启动时加载的模型 |
| LocalAI 自托管 | `localai` | `http://127.0.0.1:8080/v1` | gpt-3.5-turbo | 不需要 | openai | [申请](https://localai.io/) |  |
| Jan 本地 | `jan` | `http://127.0.0.1:1337/v1` | jan-v1-4b | 不需要 | openai | [申请](https://jan.ai/) | 先在 Jan 里开启本地 API 服务器 |
| text-generation-webui | `textgen` | `http://127.0.0.1:5000/v1` | local-model | 不需要 | openai | [申请](https://github.com/oobabooga/text-generation-webui) | 启动时加 --api 参数 |

## 云平台（3 家）

| 服务商 | id | 接口地址 | 推荐模型 | Key 环境变量 | 协议 | 申请 Key | 备注 |
|---|---|---|---|---|---|---|---|
| Azure OpenAI | `azure` | `https://{resource}.openai.azure.com/openai/v1` | gpt-4o-mini、gpt-4o | `AZURE_OPENAI_API_KEY` | openai | [申请](https://portal.azure.com/) | 把 base_url 里的 {resource} 换成你的 Azure 资源名，模型填部署名 |
| AWS Bedrock | `bedrock` | `https://bedrock-runtime.us-east-1.amazonaws.com` | anthropic.claude-sonnet-4-5-20250929-v1:0、meta.llama3-3-70b-instruct-v1:0 | `AWS_ACCESS_KEY_ID` | cloud | [申请](https://console.aws.amazon.com/bedrock/) | 需 AWS 凭证做 SigV4 签名，原生直连未内置；建议经 OpenRouter/网关接入或用自定义兼容端点 |
| Google Vertex AI | `vertex` | `https://us-central1-aiplatform.googleapis.com/v1` | gemini-2.5-flash、gemini-2.5-pro | `GOOGLE_APPLICATION_CREDENTIALS` | cloud | [申请](https://console.cloud.google.com/vertex-ai) | 需 GCP 服务账号 OAuth，原生直连未内置；建议用 Gemini AI Studio Key 或自定义兼容端点 |

## 自定义（1 家）

| 服务商 | id | 接口地址 | 推荐模型 | Key 环境变量 | 协议 | 申请 Key | 备注 |
|---|---|---|---|---|---|---|---|
| OpenAI 兼容自定义 | `custom` | `自己填` | 自己填 | `CUSTOM_API_KEY` | openai | — | 任意 OpenAI 兼容接口，自己填地址和模型 |

## 诚实说明

- 模型名和价格会随各家更新变化，清单是预设；向导里可自定义输入模型名。
- AWS Bedrock / Google Vertex 需要云厂商签名或 OAuth 凭证，原生直连未内置；建议经 OpenRouter 等网关接入，或用自定义兼容端点。Azure OpenAI 可用，把接口模板里的 {resource} 换成你的资源名、模型填部署名。
- 昆仑万维天工、Lepton 等接口路径以各平台控制台文档为准，可用 `olaagent config set base_url=...` 改地址。
- 用量费用是按注册表粗估价算的参考值，不是账单。
