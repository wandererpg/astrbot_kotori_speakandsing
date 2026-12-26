# 神户小鸟 V2 全情绪精炼版 (Kotori V2) — GPT-SoVITS v5dev 权重包

- **GPT 权重**: `GPT_weights_v5dev/kotori_v2_v5-e15.ckpt`
- **SoVITS 权重**: `SoVITS_weights_v5dev/kotori_v2_v5_e4_s152_l32.pth`
- **数据集特性**: 16.67 分钟全情绪均衡精洗集（轻柔 86 / 日常 90 / 活力 56，零削波、零高音夹子音）
- **推荐推理参数**:
  - `speed_factor = 1.00`（严禁改写语速，确保零插值电音）
  - `cfg_rate = 0.85~0.90`（日语）/ `0.78`（中文）
  - `top_k = 10`, `top_p = 0.80~0.84`, `temperature = 0.68~0.74`, `repetition_penalty = 1.35`, `sample_steps = 32`
