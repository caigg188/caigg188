# JackyCC 主页维护

## 更新方式

源码部署到账号同名公开仓库的默认分支、启用 GitHub Actions 并允许内置令牌更新内容后，[Refresh profile](../.github/workflows/profile.yml) 会在每天北京时间 09:17 计划运行一次。实际时间可能有延迟。也可在 Actions 页手动运行。保留源码包中的隐藏目录 `.github`。公开统计和卡片排序使用内置令牌，无需常开电脑。代码行数默认保留已核实的合计值。

右侧 README 与左侧个人资料分别管理。工作流不会修改账号、头像或 Bio，建议的 Bio 如下。

> AI-native full-stack engineer. I design, build, deploy, and run products — from Mac apps to community platforms.

## 键盘上的像素猫

每次刷新按下表从上到下匹配，命中第一条后停止。状态保留到下一次成功刷新。动画只负责表情和动作。

| 屏幕 | 刷新时的条件 | 动作 |
| --- | --- | --- |
| SHIPPED | 最近 48 小时内发布了公开正式版，不含草稿和预发布 | 跳起庆祝，火箭点火 |
| ON FIRE | 截至 UTC 昨日，连续贡献至少 8 天 | 火苗和节拍跳动 |
| CHILL | 北京时间周六或周日 | 闭眼打盹 |
| AGENT | 其他情况 | 眨眼，三段指示灯依次亮起 |

## 数据口径

- Stars、Forks 和 Releases 汇总本人名下的公开非 Fork 仓库。发布次数含预发布，排除草稿。全部项目卡片按实际星数从高到低排列，零星显示空心星和 0，同星按脚本中 PROJECTS 的顺序排列。星数达到一千后使用简写，替代文本保留精确数字。LD 士多前端位于 LDStatusPro 仓库的 ld-store 目录，卡片标注同仓并链接到网站。两张卡片共享星数，页头总数只计一次。
- Merged PRs 是本人发起、已经合并的全部公开 PR，包含自己的项目。页底三条贡献由作者挑选，保持原顺序。
- Downloads 累计发布附件中已上传的用户脚本、DMG 和 ZIP 下载次数。排除校验文件和 GitHub 自动生成的源码归档。重复下载会计入。
- 贡献图使用公开可见的 GitHub 日历。从 UTC 昨天向前取满 364 天，每根柱子代表七天。匿名日历缺失时，同名仓库的工作流可使用内置令牌读取 GitHub GraphQL 日历。
- 至少有一次贡献的日期计为活跃日。最长连续天数和最近的连续天数独立计算。将窗口内同一星期几的贡献次数相加，累计最多的一天显示为 Most active on Sat 等。并列时不指定单独一天。

## 代码行数

Lines of code 表示本人名下公开和私有非 Fork 仓库默认分支的源码规模，包含测试和共同维护的代码。它不衡量个人历史净增行数。K、M、B 分别以千、百万、十亿为单位，显示约三位有效数字。

[计数脚本](count_lines.py) 用 [cloc 2.12](https://github.com/AlDanial/cloc/releases/tag/v2.12) 排除空行和注释。按文件内容跨仓库去重，跳过二进制、依赖目录、常见构建产物、可识别的生成代码、超出支持范围的文件类型及超过 8 MiB 的单个文件。其余结果取决于工具识别和排除规则。完整规则在脚本开头。

- 默认仅从 [code-lines.txt](code-lines.txt) 读取合计值。普通 [GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token) 无权读取其他私有仓库。
- 若需每次定时更新合计，可选用单独的只读令牌，在仓库 Actions Secrets 中命名为 `PROFILE_CODE_READ_TOKEN`。授权范围应覆盖要统计的本人仓库，只需读取仓库内容和元数据。范围缩小时，结果只覆盖令牌能看到的仓库。该方案会在托管运行器上临时读取这些仓库的源码。不要把令牌写进文件或日志。
- 计数步骤仅运行在同名仓库的默认分支上。专用令牌只传入计数步骤。工作流仅缓存经校验的公开 cloc 程序，仓库归档与去重后的源文件放在临时目录，完成后清理。没有私有授权、未发现私有仓库或取数失败时，保留上次合计。公开文件仅写入缩写后的一个数值。
- 也可仅在可信的本机上计数。使用有读取权限的 GitHub CLI，在工作区依次运行 `python3 -B tools/count_lines.py` 和 `python3 -B tools/refresh.py`，前者还需要 Perl。两条命令均不会推送文件。

## 展示与容错

常用工具前 10 个固定展示，其余 40 个通过 SVG 循环滚动。启用系统的「减少动态效果」时，支持该媒体查询的客户端会使用静态列表。工具清单来自实际开发环境及项目依赖，经过人工选择。公开统计与可选的私有代码计数分开运行。

更新范围为两份 README 中的卡片排序与替代文本、页头 SVG、对应的项目卡及代码行数合计。数据无变化时跳过提交。数据不完整或模板缺失时停止，不推送残缺内容。并发刷新会取消旧任务。遇到分支保护或远端有更新时，工作流不会强制覆盖。

可选的本地刷新命令为 `python3 -B tools/refresh.py`，需要 Python 3.10 及以上、curl 和已登录且支持 `--slurp` 的 GitHub CLI。该命令仅更新工作区文件。

[GitHub 定时触发说明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) · [图标来源与许可](../assets/NOTICES.txt)
