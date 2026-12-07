# idea-capture

Kiko 的"想法捕捉"工具 - 记录灵感、自动分类、关联查找。

## 设计

### 数据模型

每条想法（Idea）包含：
- `id`: 唯一标识（时间戳 + 短随机）
- `text`: 想法内容（短文本，<200 字）
- `tags`: 手动标签（可选，逗号分隔）
- `auto_category`: 自动分类（基于关键词，见下）
- `created_at`: 创建时间
- `related`: 手动关联的其他 idea id（可选）

### 自动分类规则

| 类别 | 关键词 |
|------|--------|
| ai | llm, model, prompt, agent, rag, inference, vllm, langchain, transformer, embedding, fine-tune, spec decode, paged attention, kv cache |
| system | rust, go, c, python, memory, concurrency, io, thread, lock, gc, zero-copy, simd, mmap, arena |
| dev | cli, tool, automation, workflow, ci, cd, deploy, github, git, docker, nix, brew, homebrew, tmux, zsh, bash |
| blog | article, post, write, content, publish, index, pages, static |
| product | feature, idea, design, ux, user, requirement, spec, mvp |
| learn | read, study, understand, concept, tutorial, book, paper, doc |
| other | （以上都不匹配） |

### 文件存储

- `ideas.jsonl`: 每行一条 JSON（追加式，可 git 追踪）
- `ideas.json`: 完整索引（用于快速查询）

### CLI 命令

```bash
# 记录一条想法（自动分类 + 存入）
idea-capture add "用 Rust 写个 CLI 工具来管理 GitHub Issues"

# 带手动标签
idea-capture add -t "cli,github" "给 idea-capture 加个 webhook 推送"

# 查看所有想法（按分类分组）
idea-capture list [category]

# 查找（按关键词或 tag）
idea-capture search "github"
idea-capture search -t "cli"

# 关联两条想法
idea-capture link <id1> <id2>

# 显示某条想法及关联
idea-capture show <id>

# 统计
idea-capture stats
```

## 实现

Python 3.10+，无外部依赖（只用标准库）。单文件实现，约 500 行。

## 后续扩展

- 自动生成"关系图"（基于共现 tag / 关键词相似度）
- 导出为 Markdown（按分类归档）
- 对接 GitHub Issues（把 idea-capture 的高分想法自动开 issue）
- 自然语言分类（接入 LLM，替代关键词规则）
