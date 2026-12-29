"""Life in Bangalore daily poster.

python bot.py prepare   choose the story, make the image card and TODAY.md
python bot.py publish   post it to every platform whose keys are set
MODE = auto (daily timer) | preview | post | retry
"""
import html, json, os, re, sys, time
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
IST = timezone(timedelta(hours=5, minutes=30))
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
STATE_FILE, PENDING = ROOT / "posted.json", ROOT / "pending.json"
MODE = os.environ.get("MODE", "preview")
SECRETS = ["LINKEDIN_TOKEN", "META_PAGE_TOKEN", "X_API_KEY", "X_API_SECRET",
           "X_ACCESS_TOKEN", "X_ACCESS_SECRET"]


def env(name):
    return os.environ.get(name, "").strip()


def now():
    return datetime.now(IST)


class Uncertain(Exception):
    """The platform may or may not have accepted the post, so never auto-retry."""


# ---------- state ----------
def load_state():
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def is_done(entry):
    return any(r["status"] in ("posted", "uncertain") for r in entry["results"].values())


# ---------- blog ----------
class Text(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "blockquote", "ul", "ol"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.skip += 1
        if tag in self.BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)
        if tag in self.BLOCKS:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def paragraphs(markup):
    p = Text()
    p.feed(markup)
    p.close()
    lines = (re.sub(r"\s+", " ", x).strip() for x in "".join(p.out).split("\n"))
    return [x for x in lines if x]


def fetch_stories():
    """All stories published on or after start_date, oldest first."""
    stories, start = [], 1
    while True:
        r = requests.get(CFG["blog_url"].rstrip("/") + "/feeds/posts/default", timeout=30, params={
            "alt": "json", "orderby": "published", "max-results": 100, "start-index": start,
            "published-min": CFG["start_date"] + "T00:00:00+05:30"})
        r.raise_for_status()
        entries = r.json()["feed"].get("entry", [])
        if not entries:
            break
        for e in entries:
            link = next((l["href"] for l in e["link"] if l["rel"] == "alternate"), None)
            published = datetime.fromisoformat(e["published"]["$t"].replace("Z", "+00:00"))
            if not link or published.astimezone(IST).date() < date.fromisoformat(CFG["start_date"]):
                continue
            body = (e.get("content") or e.get("summary") or {}).get("$t", "")
            title = html.unescape(e["title"]["$t"]).strip()
            paras = paragraphs(body)
            if paras and paras[0].lower() == title.lower():
                paras = paras[1:]
            stories.append({"url": link, "title": title or CFG["blog_name"],
                            "published": published.isoformat(), "paras": paras})
        start += len(entries)
    return sorted(stories, key=lambda s: datetime.fromisoformat(s["published"]))


def excerpt(paras, limit):
    """Whole sentences from the opening of the story, up to `limit` characters."""
    out = ""
    for i, para in enumerate(paras):
        if para.endswith(":") and len(para) < 40:      # closing prompts, e.g. "To grow back:"
            break
        for j, s in enumerate(re.split(r"(?<=[.!?\u2026])\s+|(?<=[.!?\u2026][\"'\u201d\u2019])\s+", para)):
            sep = "" if not out else ("\n\n" if j == 0 else " ")
            if len(out + sep + s) > limit:
                if out:
                    return out
                return s[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "\u2026"
            out += sep + s
    return out


# ---------- captions ----------
def x_length(text):
    text = re.sub(r"https?://\S+", "x" * 23, text)
    return sum(1 if ord(c) < 0x1100 or 0x2000 <= ord(c) <= 0x201F else 2 for c in text)


def captions(story):
    tags = " ".join("#" + t for t in CFG["hashtags"])
    title, url, blog = story["title"], story["url"], CFG["blog_name"]
    long = excerpt(story["paras"], 450)
    short = excerpt(story["paras"], 220)
    base = f"{title}\n\n{long}\n\n"
    out = {
        "linkedin": f"{base}Read the full story: {url}\n\n{tags}",
        "facebook": f"{base}Read the full story: {url}\n\n{tags}",
        "instagram": f"{base}Read the full story on the {blog} blog. Link in bio.\n\n{tags}",
        "pinterest": f"{short}\n\n{tags}",
        "whatsapp": f"*{title}*\n\n{short}\n\n{url}",
    }
    ending = f"\n\n{url}" if CFG["x_include_link"] else f"\n\n#{CFG['hashtags'][0]}"
    head = title if x_length(title + ending) <= 270 else title[:200] + "\u2026"
    out["x"] = head + ending
    for limit in range(240, 30, -10):
        text = f"{head}\n\n{excerpt(story['paras'], limit)}{ending}"
        if x_length(text) <= 275:
            out["x"] = text
            break
    if not CFG["x_include_link"]:       # a link raises the price X charges for the post
        out["x"] = re.sub(r"(https?://|www\.)\S+", "", out["x"])
    return out


# ---------- image card ----------
def font(size, bold=False, italic=False):
    name = next((ROOT / "fonts").glob("Lora-Italic*" if italic else "Lora-V*"))
    f = ImageFont.truetype(str(name), size)
    f.set_variation_by_axes([700 if bold else 400])
    return f


def wrap(draw, text, f, width):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if cur and draw.textlength(trial, font=f) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + [cur] if cur else lines


def make_card(story, path):
    W, H, M = 1080, 1350, 110
    palettes = [("#F6EFE3", "#2E3A2F", "#B5532A"), ("#E9EFEA", "#1F3A3A", "#A8481F"),
                ("#F4E9E1", "#3A2B2B", "#8A5A00"), ("#E8ECF3", "#23304A", "#A34A28")]
    bg, ink, accent = palettes[sum(map(ord, story["url"])) % len(palettes)]
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    plain = lambda t: "".join(c for c in t if ord(c) < 0x250 or 0x2010 <= ord(c) <= 0x2026)
    d.text((M, 110), CFG["blog_name"], font=font(40, italic=True), fill=accent)
    for size in range(104, 50, -6):
        tf = font(size, bold=True)
        title = wrap(d, plain(story["title"]), tf, W - 2 * M)
        if len(title) <= 4 and all(d.textlength(t, font=tf) <= W - 2 * M for t in title):
            break
    y = 260
    for line in title[:5]:
        d.text((M, y), line, font=tf, fill=ink)
        y += int(size * 1.2)
    y += 60
    body, step = font(43), 64
    for limit in range(300, 40, -20):
        lines = []
        for para in plain(excerpt(story["paras"], limit)).split("\n\n"):
            lines += wrap(d, para, body, W - 2 * M) + [None]
        height = sum(step if l else step // 2 for l in lines[:-1])
        if y + height <= H - 210:
            break
    for line in lines[:-1]:
        if line:
            d.text((M, y), line, font=body, fill=ink)
        y += step if line else step // 2
    d.text((M, H - 140), re.sub(r"^https?://", "", CFG["blog_url"]), font=font(33), fill=accent)
    path.parent.mkdir(exist_ok=True)
    img.save(path, "JPEG", quality=92)


# ---------- platforms ----------
def check(r, what):
    if r.status_code >= 500 and what.startswith("publish"):
        raise Uncertain(f"{what}: HTTP {r.status_code}")
    if not r.ok:
        raise RuntimeError(f"{what}: HTTP {r.status_code} {r.text[:300]}")
    return r


def publish_call(method, url, **kw):
    """The one call that makes a post public. A lost reply is 'uncertain', not 'failed'."""
    try:
        return check(requests.request(method, url, timeout=60, **kw), "publish")
    except requests.ConnectTimeout as e:
        raise RuntimeError("could not connect") from e
    except (requests.Timeout, requests.ConnectionError) as e:
        raise Uncertain("connection lost while publishing") from e


def post_linkedin(text, image, image_url, title):
    h = {"Authorization": "Bearer " + env("LINKEDIN_TOKEN"), "X-Restli-Protocol-Version": "2.0.0"}
    api = "https://api.linkedin.com/v2"
    me = check(requests.get(api + "/userinfo", headers=h, timeout=30), "profile").json()["sub"]
    author = "urn:li:person:" + me
    reg = check(requests.post(api + "/assets?action=registerUpload", headers=h, timeout=30, json={
        "registerUploadRequest": {
            "recipes": ["urn:li:digitalmediaRecipe:feedshare-image"], "owner": author,
            "serviceRelationships": [{"relationshipType": "OWNER",
                                      "identifier": "urn:li:userGeneratedContent"}]}}),
        "register image").json()["value"]
    up = reg["uploadMechanism"]["com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]["uploadUrl"]
    check(requests.put(up, headers={"Authorization": h["Authorization"]},
                       data=image.read_bytes(), timeout=60), "upload image")
    r = publish_call("POST", api + "/ugcPosts", headers=h, json={
        "author": author, "lifecycleState": "PUBLISHED",
        "specificContent": {"com.linkedin.ugc.ShareContent": {
            "shareCommentary": {"text": text}, "shareMediaCategory": "IMAGE",
            "media": [{"status": "READY", "media": reg["asset"], "title": {"text": title}}]}},
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"}})
    return r.headers.get("x-restli-id", "ok")


def graph(path):
    return f"https://graph.facebook.com/{CFG['graph_version']}/{path}"


def meta_headers():
    return {"Authorization": "Bearer " + env("META_PAGE_TOKEN")}


def post_facebook(text, image, image_url, title):
    r = publish_call("POST", graph(env("FACEBOOK_PAGE_ID") + "/photos"), headers=meta_headers(),
                     data={"caption": text}, files={"source": ("card.jpg", image.read_bytes(), "image/jpeg")})
    j = r.json()
    return j.get("post_id") or j["id"]


def post_instagram(text, image, image_url, title):
    user = env("INSTAGRAM_USER_ID")
    c = check(requests.post(graph(user + "/media"), headers=meta_headers(), timeout=60,
                            data={"image_url": image_url, "caption": text}), "create").json()["id"]
    for _ in range(20):
        s = check(requests.get(graph(c), headers=meta_headers(), timeout=30,
                               params={"fields": "status_code"}), "status").json()["status_code"]
        if s == "FINISHED":
            break
        if s in ("ERROR", "EXPIRED"):
            raise RuntimeError("Instagram could not process the image")
        time.sleep(15)
    else:
        raise RuntimeError("Instagram took too long to process the image")
    return publish_call("POST", graph(user + "/media_publish"), headers=meta_headers(),
                        data={"creation_id": c}).json()["id"]


def post_x(text, image, image_url, title):
    from requests_oauthlib import OAuth1
    auth = OAuth1(env("X_API_KEY"), env("X_API_SECRET"), env("X_ACCESS_TOKEN"), env("X_ACCESS_SECRET"))
    m = check(requests.post("https://api.x.com/2/media/upload", auth=auth, timeout=60,
                            data={"media_category": "tweet_image"},
                            files={"media": ("card.jpg", image.read_bytes(), "image/jpeg")}), "upload image")
    r = publish_call("POST", "https://api.x.com/2/tweets", auth=auth,
                     json={"text": text, "media": {"media_ids": [m.json()["data"]["id"]]}})
    return r.json()["data"]["id"]


PLATFORMS = {
    "linkedin": (post_linkedin, ["LINKEDIN_TOKEN"]),
    "facebook": (post_facebook, ["META_PAGE_TOKEN", "FACEBOOK_PAGE_ID"]),
    "instagram": (post_instagram, ["META_PAGE_TOKEN", "INSTAGRAM_USER_ID"]),
    "x": (post_x, ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"]),
}


def scrub(text):
    for s in SECRETS:
        if env(s):
            text = text.replace(env(s), "***")
    return text


# ---------- commands ----------
def prepare():
    PENDING.unlink(missing_ok=True)
    state = load_state()
    if MODE == "auto" and any(e["date"] == str(now().date()) and is_done(e) for e in state["stories"]):
        return print("Already posted today.")
    stories = fetch_stories()
    if MODE == "retry":
        if not state["stories"]:
            return print("Nothing to retry.")
        story = next((s for s in stories if s["url"] == state["stories"][-1]["url"]), None)
        if not story:
            sys.exit("The last story is no longer in the blog feed.")
    else:
        done = {e["url"] for e in state["stories"] if is_done(e)}
        story = next((s for s in stories if s["url"] not in done), None)
        if not story:
            return print(f"No unposted story dated {CFG['start_date']} or later. Nothing to post.")
    slug = re.sub(r"[^a-z0-9-]", "", story["url"].rsplit("/", 1)[-1].replace(".html", "").lower())
    card = f"cards/{story['published'][:10]}-{slug}.jpg"
    make_card(story, ROOT / card)
    caps = captions(story)
    PENDING.write_text(json.dumps({"url": story["url"], "title": story["title"], "card": card,
                                   "captions": caps}, ensure_ascii=False), encoding="utf-8")
    md = [f"# {story['title']}", f"![card]({card})",
          "Post these two by hand: save the picture above, then copy the text."]
    order = ["whatsapp", "pinterest", "linkedin", "facebook", "instagram", "x"]
    for name in order:
        if name == "linkedin":
            md.append("---\nThe bot posts these itself, once their keys are set:")
        md.append(f"## {name.capitalize()}\n```text\n{caps[name]}\n```")
    md.insert(4, f"Pinterest link: {story['url']}")
    (ROOT / "TODAY.md").write_text("\n\n".join(md) + "\n", encoding="utf-8")
    print("Prepared:", story["title"])


def wait_until_post_time():
    h, m = map(int, CFG["post_time_ist"].split(":"))
    wait = (now().replace(hour=h, minute=m, second=0, microsecond=0) - now()).total_seconds()
    if 0 < wait <= 45 * 60:
        print(f"Waiting {wait / 60:.0f} minutes until {CFG['post_time_ist']} IST", flush=True)
        time.sleep(wait)


def publish():
    if not PENDING.exists():
        return print("Nothing to post.")
    job = json.loads(PENDING.read_text(encoding="utf-8"))
    if MODE == "preview" or (MODE == "auto" and not CFG["live"]):
        return print("Preview only. Open TODAY.md to see the card and texts. Nothing was posted.")
    ready = [n for n, (_, keys) in PLATFORMS.items() if all(env(k) for k in keys)]
    if not ready:
        return print("No platform keys are set yet. Nothing was posted.")
    if MODE == "auto":
        wait_until_post_time()
    state = load_state()
    entry = next((e for e in state["stories"] if e["url"] == job["url"]), None)
    if not entry:
        entry = {"url": job["url"], "title": job["title"], "results": {}}
        state["stories"].append(entry)
    entry["date"] = str(now().date())
    problems = []
    for name in ready:
        if entry["results"].get(name, {}).get("status") in ("posted", "uncertain"):
            continue
        try:
            pid = PLATFORMS[name][0](job["captions"][name], ROOT / job["card"],
                                     f"{env('IMAGE_BASE')}/{job['card']}", job["title"])
            result = {"status": "posted", "id": str(pid)}
        except Uncertain as e:
            result = {"status": "uncertain", "error": scrub(str(e))}
            problems.append(f"{name}: may or may not have posted, please look at your page ({scrub(str(e))})")
        except Exception as e:
            result = {"status": "failed", "error": scrub(f"{type(e).__name__}: {e}")[:400]}
            problems.append(f"{name}: {result['error']}")
        entry["results"][name] = result
        save_state(state)
        print(name, result["status"])
    if "linkedin" in ready and env("LINKEDIN_TOKEN_DATE"):
        left = 60 - (now().date() - date.fromisoformat(env("LINKEDIN_TOKEN_DATE"))).days
        if left <= 7:
            problems.append(f"Renew the LinkedIn token: about {left} days left")
    if problems:
        sys.exit("ATTENTION\n" + "\n".join(problems))     # a failed run makes GitHub email you


if __name__ == "__main__":
    {"prepare": prepare, "publish": publish}[sys.argv[1]]()
