# Overlap 观众体验

手机浏览器直接打开静态页面。每位观众在本浏览器切换林禾与周野，体验改意愿、收到匿名邀请、独立确认和披露。两份虚构报告和演示授权已预先载入。页面只读取同源静态文件，使用本地存储记住这个浏览器的答复。底部「重新开始」清空演示进度。

在本目录运行 `node build.mjs` 生成可部署的 `dist/`。运行 `node --test scenario.test.mjs` 验证确认与撤销。需要与原生 App 同步样例时，在 Overlap 仓库使用 Node 24 执行 `node build.mjs --sync`，从相邻的 `mobile/src/model.ts` 和 `demo.json` 生成浏览器模块，并复制使用中的 App 图片。
