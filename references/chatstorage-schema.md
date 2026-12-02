# WhatsApp macOS ChatStorage.sqlite: verified schema notes

Container: `~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/`. Message DB: `ChatStorage.sqlite`. Names: `ContactsV2.sqlite`.
Open read-only with `file:…?mode=ro` (URI). Never use `immutable=1`: it skips the WAL, so you'd get stale data. Never write.
Dates are Core Data seconds: add 978307200 to get unix time.

## Chats: ZWACHATSESSION
- `ZSESSIONTYPE`: 0 = 1:1, 1 = group, 4 = community announcements, 3 = someone's status, 2 = status broadcast.
  Statuses (3) make up most of the raw unread total: exclude them by default.
- `ZUNREADCOUNT` is a per-chat count only; there is no read pointer. `ZARCHIVED`, `ZHIDDEN`, `ZREMOVED`, `ZPARTNERNAME`, `ZCONTACTJID`.
- `ZFLAGS & 0x4000000` = not in the address book (saved contacts never have it). If that bit is set and the name is a real
  name rather than a number, the chat is a verified business.
- Mute: `ZWACHATPUSHCONFIG.ZMUTEDUNTIL` (joined on `ZJID`), in Core Data seconds, compared with now.
- `ZLASTMESSAGETEXT` is base64 protobuf: don't use it.

## Messages: ZWAMESSAGE
- `ZISFROMME`, `ZMESSAGEDATE`, `ZTEXT`, `ZSTANZAID` (the id that quotes and reactions point to), `ZGROUPMEMBER`, `ZMEDIAITEM`, `ZMESSAGEINFO`.
- Types: 0 text, 1 image, 2 video, 3 audio, 4 contact, 5 location, 7 link, 8 doc (`ZTEXT` = file name), 11/13 gif,
  14 deleted (`ZTEXT` holds a raw id: render it as "[deleted message]"), 15 sticker, 66 album header (followed by type-1 images),
  46 group-only item with no text, 71 Meta AI answer, 58 = own system row.
  System/noise (never counted as unread, hidden): 6 group events, 10 call/notice, 58, 59.
  Business templates: 32/41/42/43 (headers/buttons; a strong spam signal). 19/20/30 appear only in 1:1 chats from businesses.
- `ZMESSAGESTATUS` for incoming messages (8 read, 6 delivered) is NOT a reliable unread flag: many old, read messages still show 6.
- Sender in groups: `ZGROUPMEMBER -> ZWAGROUPMEMBER.ZMEMBERJID` (mostly `@lid`). `ZWAGROUPMEMBER.ZFIRSTNAME` and
  `ZWAMESSAGE.ZPUSHNAME` are base64 protobuf: ignore them.

## Protobuf blobs (decode with a minimal varint parser)
- Reactions: `ZWAMESSAGEINFO.ZRECEIPTINFO`, field 7 → repeated 1 {1 id, 2 sender jid, 3 emoji, 4 ms timestamp}.
- Replies/quotes: `ZWAMEDIAITEM.ZMETADATA`, field 5 = quoted `ZSTANZAID`, 6 = quoted sender jid.
- Link preview: `ZMETADATA` 19 → 6 {1 url, 6 title}. Link/media messages also keep the title or caption in `ZWAMEDIAITEM.ZTITLE`.

## Media, names, me
- File: `<container>/Message/<ZWAMEDIAITEM.ZMEDIALOCALPATH>`. Missing file = not downloaded. The path contains spaces
  ("Group Containers"): copy files to a space-free tmp path before showing them with `MEDIA:`.
- Names: ContactsV2 `ZWAADDRESSBOOKCONTACT.ZFULLNAME` (keyed by `ZWHATSAPPID` and `ZLID`), then `ZWAPROFILEPUSHNAME`
  (show as `~pushname`), then the number. Strip U+200E/U+202A-U+202E marks and NBSPs from names.
- My IDs: plist `Library/Preferences/group.net.whatsapp.WhatsApp.shared.plist` key `OwnJabberID` (phone), plus my
  own ContactsV2 row's `ZLID`. Mentions in text look like `@<lid digits>`; resolve the others to names.

## Unread span algorithm (what wa_db.py does)
1. Boundary = the N-th newest incoming message that isn't a system row (N = `ZUNREADCOUNT`).
2. If my own last message is newer than that, start after it. If nothing incoming follows, it's a ghost count (read on the phone).
3. If the newest incoming message is a system row and the boundary is more than 7 days older, it's a ghost count (community notice).
4. Add K messages of context before the boundary. Ghost counts are listed as `ignored` so `list` equals the app's Unread chip.
