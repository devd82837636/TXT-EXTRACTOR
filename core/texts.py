START = """**Hello {mention}**

I extract direct links from online course apps and hand them over as a clean `.txt` file.

Pick a mode below, or use `/appx` to point me at any Appx host."""

FORCE_SUB = """**{mention}**

Join the update channel first, then send `/start` again."""

MODES = """**Choose a mode**

Custom - you supply an API host
Manual - pick a platform from the list"""

CUSTOM = """**Custom mode**

Send any Appx API host, for example `tcsexamzoneapi.classx.co.in`.

Supported engines are detected automatically."""

MANUAL = """**Manual mode - page {page}/{total}**

Pick the platform you want to extract."""

ASK_CREDS = """**Send credentials**

`email*password` - apna account
`userid*token` - token, password share nahi hota

Beech me `*` zaroori hai. `/howto` par poora guide hai."""

ASK_USERID = "**Send the User ID that belongs to that token.**"

ASK_COURSE = "**Send the Course ID from the list above.**"

ASK_TIMEOUT = "**No input received, cancelled. Send `/start` again.**"

BAD_FORMAT = "**Unreadable input.** Send it as `email*password` or `userid*token`."

PREMIUM_ONLY = "**Premium required.** Send `/plans` to see options."

WORKING = "**Working on it, this can take a while.**"

NO_COURSES = "**No courses found on that account.**"

NO_LINKS = "**No links found. The course may be empty or the API host changed.**"

NO_LINKS_NON_APPX = "**No links found.** This host may not speak the Appx API. Try another host."

DONE = "**Done. {count} links extracted.**"

FAILED = "**Failed: `{error}`**"

CAPTION = "**App:** `{app}`\n**Course:** `{course}`\n**Links:** `{count}`"

CACHED = "**Served from cache.** Send again after the cache window for a fresh run."

TIMEOUT = "**Timed out after {seconds}s.** The host is slow, try a smaller batch."

HOST_DOWN = "**`{host}` is not reachable right now.** Try again later or pick another platform."

NO_PURCHASES = (
    "**Is account me koi purchased course nahi mila.**\n\n"
    "Course ID pata hai to seedha bhej do. Warna login karke try karo."
)

NO_COURSE_ID = "**Course ID chahiye. Purchase list khali thi.**"

GUEST_NOTE = "**Guest mode - bina login try kar raha hoon.**"

GUEST_EMPTY = (
    "**Guest mode me links nahi mile - host gated hai.**\n"
    "Login karo, ya `/settoken` se token save karo."
)

STORED_EMPTY = (
    "**Saved token se links nahi mile.** Token expire ho gaya hoga. "
    "`/deltoken <host>` karke dobara try karo, ya login karo."
)

ASK_BATCH = "**Batch ka naam bhejo.** `/skip` se default rahega."

ASK_QUALITY = "**Quality choose karo.**"

ASK_THUMB = "**Thumbnail photo bhejo.** `/skip` se bina thumbnail jaayega."

ASK_FOOTER = "**Footer me kya likhna hai?** Apna naam, channel ya bot ka naam. `/skip` se khaali."

OPTIONS_DONE = "**Set:** `{batch}` | `{quality}` | thumb `{thumb}` | footer `{footer}`"

MEDIA_START = "**Shuru kar raha hoon - videos mp4, PDFs document.**"

MEDIA_DONE = "**Ho gaya.** Bheje: {sent} / {total}. Skip (size cap): {skipped}. Fail: {failed}."

VIDEO_USAGE = "**Usage:** `/video <link>`\n\nTxt me se koi bhi link copy karke bhej do."

VIDEO_WORKING = "**mp4 me convert kar raha hoon.**"

VIDEO_FAILED = "**Convert fail:** `{error}`"

VIDEO_NO_FFMPEG = "**ffmpeg nahi mila.** Docker/VPS par `ffmpeg` install karo."

VIDEO_CAPTION = "**{mb} MB** - mp4, Telegram me play hoga."

PLANS = """**Premium**

Free tier has no daily limit here, premium unlocks every platform without restriction.

Send `/myplan` to check your status."""

HOWTO = """**Kaise login karna hai**

Login optional hai - agar admin ne us platform ka token save kiya hai to seedha chalta hai. Warna apna account dena padega.

**Appx hosts**
`email*password` bhejo.
Ya `userid*token` bhejo (token zyada safe, password share nahi hota).

**ClassPlus**
Pehli line me org code, doosri line me 10 digit phone. Phir OTP aayega. Ya seedha access token bhej do.

**Physics Wallah**
Mobile number bhejo, OTP aayega, phir token milega jo save kar sakte ho. Ya seedha token bhej do.

**Khan GS** - `phone*password`
**Careerwill** - `email*password` ya token
**Exampur** - `email*password`

**Dhyan rakho**
- Beech me `*` zaroori hai, space nahi
- Password me `*` ho to pehle wale `*` par hi split hoga
- Galat password par "login rejected" aata hai
- OTP 5 minute me expire ho jaata hai"""

HELP = """**Commands**

`/start` - menu
`/appx <host>` - custom Appx host
`/howto` - login guide
`/plans` - premium info
`/myplan` - your plan
`/video <link>` - link ko mp4 me convert
`/help` - this list

**Admin**

`/add_premium id 30 day`
`/remove_premium id`
`/chk_premium id`
`/broadcast` (reply)
`/stats`
`/status`
`/eval code`
`/sh command`
`/checkhosts`
`/freecheck host course_id`
`/settoken host user_id token`
`/deltoken host`
`/hosttokens`"""
