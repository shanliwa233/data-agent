"""检索与召回（P1-10 ~ P1-13）。

- `embedding`：bge-m3 走 OpenAI 兼容 `/embeddings` 端点；未配置端点时用本地
  确定性哈希向量兜底（只保证可复现，不承担语义质量）；
- `vector_store`：Milvus 三集合；Milvus 不可达时退内存索引，召回降级为
  向量 + 关键词混合，置信度整体下调；
- `documents`：把表/列注释、术语同义词、样例与低基数值拼成检索文档；
- `service`：建库、两阶段 Linking、Few-shot 与值检索的唯一入口。
"""