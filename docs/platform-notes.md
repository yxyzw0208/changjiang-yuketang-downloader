# 长江雨课堂接口笔记

记录时间：2026-12。仅保留本项目实际使用的接口，便于平台更新后定位问题。
示例中的个人数据、Cookie、签名参数均已省略。

## 登录与请求上下文

- 网页入口：`https://changjiang.yuketang.cn/web`，登录后进入 `/v2/web/index`。
- 登录方式：微信或雨课堂 App 扫码（也支持手机号/学校入口，当前项目走浏览器扫码）。
- 登录态保存在 `data/profile` 的 Chromium Profile 中，由 Playwright 持久化复用。
- 登录检测：`GET /api/v3/user/basic-info`，`code == 0` 且 `data.id` 存在即视为已登录。
- 实测课程、课堂、课件接口只需要该 Profile 的 Cookie；`context.request` 可直接请求，不需要额外复制 `xtoken`。

## 课程列表

```http
GET /v2/api/web/courses/list?identity=2
```

- `identity=2`：我听的课。每个 `list[]` 项就是一门课的一个班级，含：
  - `classroom_id`：后续课堂列表使用
  - `name`：班级全名
  - `course.id` / `course.name`：课程 ID 和课程名
  - `teacher.name`：教师
- `identity=1`：我教的课。数据在 `list[].classrooms[]` 中，需要展开每个班级。
- 响应外层字段为 `errcode` / `errmsg`，成功时 `errcode == 0`。

## 课堂列表

```http
GET /v2/api/web/logs/learn/{classroom_id}?actype=-1&page=0&offset=20&sort=-1
```

- 返回 `data.activities[]`。其中 `type == 14` 是“课堂”类型的学习记录。
- 关键字段：
  - `id`：`activity_id`
  - `courseware_id`：`lesson_id`，课件接口使用
  - `title`、`create_time`、`is_finished`、`attend_status`
- 课堂按时间倒序返回。`page` 从 0 递增；实测部分课程会返回 `has_more=true` 但下一页为空，因此应循环到“空页”或“没有新增 lesson_id”为止。
- 一条“课堂”记录的详情页路由形式为：
  `/v2/web/student-lesson-report/{classroom_id}/{lesson_id}/{activity_id}`

## 课堂课件

课堂详情页实际把内容放在 iframe 中：`/m/v2/lesson/student/{lesson_id}/...`，页面上的“课件”页签对应以下接口。

### 1. 课件 ID

```http
GET /api/v3/classroom-report/student/lesson-info?lesson_id={lesson_id}
```

取 `data.presentationIds[]`。一个课堂里可能有多份课件。

### 2. 课件标题和元数据

```http
GET /api/v3/lesson-summary/student/presentation?lesson_id={lesson_id}&presentation_id={presentation_id}
```

返回 `data.presentation`（`title`、`width`、`height` 等）以及 `data.slides[]`。

### 3. 幻灯片列表和临时图片地址

```http
GET /api/v3/classroom-report/student/ppt?lesson_id={lesson_id}&presentationId={presentation_id}
```

返回 `data.slideList[]`，每项至少包含：

```json
{
  "id": "...",
  "index": 1,
  "presentationId": "...",
  "cover": "https://changjiang-private-qn.yuketang.cn/slide/.../cover541_....jpg?e=...&token=..."
}
```

- `cover` 不是缩略图地址，而是该页幻灯片图片，实测为 `1280x720` 的 JPEG。
- 地址带 `e` 和 `token`，会在数小时后失效。每次下载应重新调用上述接口拿新地址；遇到 403/410 时刷新课件列表并重试一次。
- 多份课件的下载顺序按 `presentationIds` 顺序；每份内部按 `index` 升序。

### 实测结果

实测一个包含两份课件的课堂：两份课件分别为 59 页、89 页，合计 148 页。逐页下载后合并的 PDF 为 148 页，页面尺寸为 960×540 pt（对应 1280×720 图片）。

## 本项目未使用的入口

- “学习资料”“课程资料”等附件下载入口
- 课堂回放的视频/音频流
- 讨论区、公告、测验、成绩单

这些入口后续可按同样方式用 Playwright 抓取接口后加入适配层。
