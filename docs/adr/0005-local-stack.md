# 本机部署与前后端分离

单人一周内交付本机单用户演示，采用 React、TypeScript 和 Vite 制作并沿用可交互原型。FastAPI 模块化单体通过 REST 和 SSE 提供业务数据和进度，SQLite 与 SQLAlchemy 管理元数据，Alembic 管理迁移，文件和索引保存在本地。

训练独立于在线推理。LangGraph 编排受控审查，BGE 与 BM25 的结果通过 RRF 融合，向量索引使用 FAISS。