# 长 Prompt 干扰实验台

[English](README.md) · [模拟样例数据](examples/demo/run.json)

**A5 实测记录：**[实验结果与后续对照方案](experiments/README.md)。

两个长 Prompt 突然到达时，短请求要多等多久？这个工具向同一个 SGLang 服务发两轮请求。两轮短请求的发送节奏相同，混合轮额外插入长 Prompt。报告把两轮的请求时间线对齐，显示等待首段输出、流式生成和首次收到可见文本的时间。

## 一次实测

在一台 16 die 的昇腾 A3 节点上（SGLang 0.5.24、DeepSeek-V4.1-Flash、最大并发 256、开启投机解码），服务预热后两轮以相同速率各发送 24 个短请求，混合轮额外插入两个约 4,850 输入 token 的长 Prompt。所有请求均完成。表中对比两轮各 18 个安排在插入时刻及之后的对应短请求，统计它们收到首段输出所需的时间。

| 负载 | P50（中位数） | P95 |
| --- | ---: | ---: |
| 纯短请求 | 0.90 秒 | 1.70 秒 |
| 短请求加两个长 Prompt | 1.06 秒 | 7.35 秒 |

P50 是首段输出延迟的中位数，大约一半的请求能在这个时间内收到首段输出。P95 是第 95 百分位数。这次成对实验每组有 18 个样本，按最邻近秩计算的 P95 等于组内最大值。大部分短请求不受影响：把 P95 推到 7.35 秒的是两个恰好在长 Prompt prefill 完成前发出的请求，它们在队列里等长 Prompt 先跑完，这也是中位数几乎不变的原因。完整的宽度与长度序列见 [A3 实验记录](experiments/2026-12-08-a3-16die-burst-width.md)。

## 打开报告

克隆或下载仓库后，用 Python 3.10 以上版本离线生成模拟示例，也可以用 JSON 重建报告。

```sh
python lab.py demo
python lab.py render examples/demo/run.json --out runs/example.html
```

在浏览器打开 `runs/demo/report.html` 或 `runs/example.html`。虚线是长 Prompt 发出的时刻，白色标记是首次收到非空回答文本的时刻。首段输出统计同时接受非空推理片段和回答片段。

## 在自己的服务上运行

启动支持流式 `/v1/chat/completions` 的 SGLang 服务，把 `--model` 换成 `/v1/models` 返回的服务名。如果服务要认证，先在环境变量中设置 `PREFILL_LAB_API_KEY`。

```sh
python lab.py capture --base-url http://127.0.0.1:30000/v1 --model YOUR_SERVED_MODEL
```

实测前可以分别发送有代表性的短请求和长请求来预热服务。再用 `--order mixed-first` 复测，可检查试验顺序的影响。`--long-repeats` 控制合成文本的重复次数。服务返回 usage 时，报告会记录实际 token 数。

汇总对比从插入时刻起两轮中对应的短请求。P50 和 P95 只统计完整结束的流，并列出完成数量。首段输出延迟从客户端计时，包含网络、排队、prefill 和响应传输。

## 测已经开始出字的请求会停多久

离线试跑可先执行 `python lab.py demo --json-only`，再执行 `python lab.py inspect runs/demo/run.json`。

让短请求持续生成，再插入限制输出长度的长 Prompt。`--warmup-workload` 会用有代表性的长、短请求各预热一次。

```sh
python lab.py capture --base-url http://127.0.0.1:30000/v1 --model YOUR_SERVED_MODEL \
  --max-tokens 64 --long-max-tokens 1 --long-repeats 320 --warmup-workload \
  --label baseline --json-only --out runs/baseline
python lab.py inspect runs/baseline/run.json --json runs/baseline-summary.json
```

`inspect` 输出首段延迟和流式停顿。只有在两轮都跨过长请求插入时刻、前后都有非空回答片段的短请求位置，才进入停顿统计。指标是与插入后前两秒相交的最长相邻片段间隔，可用 `--window-ms` 调整。一个 SSE 片段可以包含多个 token 或部分 token。

改变一项服务端参数（例如 `--chunked-prefill-size`），重新采集同一负载，保存到 `runs/candidate`，然后运行：

```sh
python lab.py compare runs/baseline/run.json runs/candidate/run.json \
  --max-extra-ttfo-ms 100 --max-extra-stall-ms 150 --min-pairs 3 --json runs/compare.json
```

比较仅使用两次采集中共同的短请求位置。先逐条计算「混合轮减对照轮」的额外延迟，再取这些差值的 P95。`Change` 是候选配置相对基线增加的毫秒数。超出阈值返回退出码 `1`，样本不足或请求未全部完成时返回 `2`。现有旧记录仍可用于首段延迟分析。

输出保存非空回答片段的时间戳、请求状态和 token 用量。Prompt 正文、回答内容、服务地址和认证信息均不会写入报告。
