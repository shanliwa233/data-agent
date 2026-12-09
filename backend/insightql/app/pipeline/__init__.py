"""七步流水线（recall → schema_linking → generate → guard → exec → insight → audit）。

W3 起在此实现 LangGraph 编排；P0 W1 只保留包边界，禁止把业务逻辑塞进 api 层。
"""
