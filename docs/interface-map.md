# SkoleIntra interface map (parent role)

What the library reads, and where. Everything is plain `GET` after login. The
library posts only the login form and, when you call them, the read-state
update and the message form below. Reading a thread does not change unread markers or
read receipts. Examples use invented data.

`{C}` is the child's base path: `/parent/{id}/{slug}`, e.g.
`/parent/1001/Anna_B%C3%B8gh`. Note that the homework/weekly-plan pages glue
`item` directly onto the slug: `/parent/1001/Anna_B%C3%B8ghitem/...`.

SkoleIntra sends very large response headers. aiohttp needs
`max_line_size`/`max_field_size` of about 64 KiB.

## Login

1. `GET /Account/IdpLogin` → HTML form with `input[name=__RequestVerificationToken]`.
2. `POST /Account/IdpLogin` with `__RequestVerificationToken`, `RoleType=Parent`,
   `UserName`, `Password`.
   * Wrong credentials: the response is the login form again (has `input[name=Password]`).
   * Success: an auto-submitting SAML form (`<form action=... method=post>` with hidden inputs).
3. `POST` the SAML form to its `action` → redirects to `{C}/Index` of one child.

A session that has expired redirects any page to `/Account/...`.

## Children

Any parent page. The *other* children are links in
`#sk-personal-menu-container a[href^="/parent/"]` whose text is
`"<name> <class>"` (the settings link `/settings/` and `/Account/LogOff` are
ignored). The current child is in the URL, and its name/class is in
`.sk-personal-menu-button-text` (`"Anna Bøgh 1A"`).

## Homework book (lektiebog)

* `{C}item/weeklyplansandhomework/diary` → contains a link
  `…/weeklyplansandhomework/diary/{diaryId}`.
* `{C}item/weeklyplansandhomework/diary/notes/{diaryId}` → the entries:

```html
<ul class="sk-list">
  <li>
    <div class="sk-white-box">
      <b>Torsdag, 17. dec. 2026:</b>
      <div class="sk-user-input">
        <table><tbody>
          <tr><td><strong>FAG</strong></td><td><strong>LEKTIER</strong></td></tr>
          <tr><td>DANSK</td><td>Læs s. 22-23</td></tr>
          <tr><td>MATEMATIK</td><td><table><tbody><tr><td>Opgave 1<br/>Opgave 2</td></tr></tbody></table></td></tr>
          <tr><td>ENGELSK</td><td>&nbsp;</td></tr>
        </tbody></table>
      </div>
      <div><ul class="h-nobullet h-noindent">
        <li><a href="/file/diary/123/Ugens%20dyr.docx">Ugens dyr.docx</a></li>
      </ul></div>
    </div>
  </li>
</ul>
```

Some teachers write free text instead of a table: `<p><strong>Dansk</strong></p><p>Læs 20 min.</p>`.

## Weekly plans (ugeplaner)

* `{C}item/weeklyplansandhomework/list` – some schools render links
  `…/item/class/{WW-YYYY}`; others build the list in the browser, so the
  client falls back to the current week.
* `{C}item/weeklyplansandhomework/item/class/{WW-YYYY}` → JSON in the attribute
  `data-clientlogic-settings-WeeklyPlansApp` (HTML-escaped):

```json
{"SelectedPlan": {
  "FormattedWeek": "51-2026", "ClassOrGroup": "1A",
  "GeneralPlan": {"LessonPlans": [
     {"Subject": {"Title": "Matematik", "FormattedTitle": "Matematik"},
      "Content": "<p>Matematikbogen s. 62-67.</p>", "Attachments": []}]},
  "DailyPlans": [
     {"Date": "2026-12-14T00:00:00", "Day": "Mandag", "FormattedDate": "14. dec.",
      "LessonPlans": [{"Subject": {"Title": "Dansk"}, "Content": "<p>Lucia</p>"}]}],
  "Attachments": [{"HrefAttributeValue": "/file/...", "Text": "plan.pdf"}]}}
```

`SelectedPlan` is `null` when the week has no plan.

## Timetable (skema)

`{C}/schedules/schedule/scheme?weekStartDate=YYYY-MM-DD` → a CSS grid in
`.sk-schedule-table-container`:

* time slots: `.sk-ws-secondary.sk-rg-row-N` with text `08:05 - 09:05`
* day headers: `.sk-ws-primary.sk-ws-header.sk-rg-col-N` with `<span>Mandag</span><span>14. dec.</span>`
* lessons: `.sk-ws-primary.sk-rg-row-N.sk-rg-col-M` → `.sk-schedule-table-lesson-content span`
  with `TEACHER SUBJECT ROOM`; substitutes in `.sk-schedule-absent-teacher-block`
  (`"XY er vikar for AB"`).

## Messages (beskeder)

* Inbox: `{C}/messages/conversations` → JSON in
  `data-clientlogic-settings-MessageConversationsWithArchiveFunctionality`, key
  `Conversations`: `ThreadId`, `Subject`, `MessagesCount`, `LatestMessageId`,
  `LatestInboxMessageId`, `HasAttachments`, `Date` (`"7. dec."`), `IsUnread`, `UnreadMessagesCount`,
  `ProfileImageViewModel.Name/Initials`, `ThreadParticipantsString`,
  `HeadersOfThreadedMessages[].BodyPreview`.
* Search: `{C}/messages/conversations/search?searchRequest=<text>` → JSON
  `{"Messages": [same as Conversations], "OverallCountOfSearchResult": n}`.
* Thread: `{C}/messages/conversations/loadmessagesforselectedconversation?threadId=…&takeFromRootMessageId=<LatestMessageId>&takeToMessageId=0&searchRequest=`
  → JSON list: `Id`, `Subject`, `BaseText` (HTML), `SenderName`,
  `SentReceivedDateText` (`"Mandag, 30. nov. 2026 11:25"`),
  `AttachmentsLinks[]{HrefAttributeValue, Text}`, `Recipients{group: [{Name}]}`.
  Loading a thread this way does not mark it as read.
* Attachments: `GET /file/messageattach/<id>/<name>`.
* Mark as read/unread (the only write): `POST {C}/messages/UpdateMessagesReadState`
  with `X-Requested-With: XMLHttpRequest` and a jQuery-style form body:
  `selectionState[ThreadIds][]=<ThreadId>`, `selectionState[LatestMessageId]`,
  `selectionState[LatestInboxMessageId]`, `isRead=true|false`. A message without
  a thread sends `selectionState[MessageIds][]=<LatestInboxMessageId>` instead.
  This is what the web page posts for "Markér som læst" (`skoleintra.js`,
  `sendUpdateReadStateRequest`). The answer body is empty.
* Recipients: `GET {C}/messages/Recipients/{Group}` → JSON list
  `[{EncodedId, Name, IsActive, ChildItems}]`. The library reads `Staff`
  (`EncodedId` is the initials, e.g. `KH`) and `SchoolManagement`. The page
  also knows `Students`, `Parents`, `JointRecipient`, `StaffTeam` and
  `ParentClassCouncil`.
* New message (writes): `GET {C}/messages/create/message?type=Conversations&pageIndex=1`
  shows a form that posts back to the same URL. Fields, in order: three recipient
  pickers (`RecipientsGroup`, `RecipientsSubGroup`, `ShowInactiveUsers`, then
  `ComposeMessage.RecipientsEncodedIds` / `CcRecipientsEncodedIds` /
  `BccRecipientsEncodedIds`), `ComposeMessage.DraftMessageId=0`,
  `NewMessageType=New`, `MessageTabType=Conversations`,
  `ForwardOrReplyMessageId=0`, `ComposeMessage.Subject` (max 50),
  `ComposeMessage.MessageBody` (HTML from CKEditor), `ComposeMessage.AttachmentsJson`,
  `UploadResultsJson`. The "Send" and "Kladde" buttons add
  `ComposeMessage.MessagePostAction=Send|Draft` (`SetFormActionIfMultipleSubmit`).
  No antiforgery token. Recipients are comma separated ids (`KH,MM`); the
  page's own picker posts JSON (`[{"Identifier":"KH","Name":…,"Type":0}]`),
  which the server answers with HTTP 500 on the draft endpoint. After a
  successful post the server redirects to `{C}/messages/conversations/1`; a
  rejected message shows the form again with `.validation-summary-errors`.
* Reply (writes): `GET {C}/messages/conversations/replyall?threadId=…&messageId=<LatestInboxMessageId>&all=false`
  ("Svar"; `all=true` is "Svar alle"). The same form, prefilled with
  `NewMessageType=Reply`, `ForwardOrReplyMessageId`, the thread subject (no prefix), the
  sender's id and a quote of the message (after an empty `<p><br></p>`) in
  the body. It posts to the same URL without `all`. Opening it marks the
  thread as read. Reply drafts (both buttons and the ajax endpoint) answer
  HTTP 500.
* Drafts: `POST {C}/messages/create/message/draft` (ajax autosave, same fields)
  → `{"draftMesssageId": n}` (sic); list `{C}/messages/draft`, open
  `{C}/messages/draft/message/{n}`, delete `POST {C}/messages/delete/message/draft`
  with `draftMessageId`. The library uses none of them; they were how the
  message form was tested without sending anything.
* Paging (`getconversationsbypageindex`) answered HTTP 500 in our tests; the
  library uses search to reach older messages.

## School calendar

`{C}/calendareventsource/SchoolEvents?departmentIds=%5B0%5D&start=<unix>&end=<unix>`
→ JSON list: `id`, `title`, `start`/`end` (`"2026-12-14T00:00:00.0000000"`),
`startTimestamp`/`endTimestamp`, `allDay`, `description`, `location[]`.

## Monthly plans (månedsplaner)

Not a SkoleIntra module: SFO/clubs mail them as PDF attachments. The client
searches messages for `månedsplan`, opens the threads with attachments and picks
PDFs whose name says *månedsplan* (or the only PDF in a thread whose subject
does). The PDF parser is described in `src/foraeldreintra/monthly_plan.py`.
