# Setup guide

Do the parts in order. LinkedIn alone is enough to go live; add the others when you like.
Website menus change, so a button may have a slightly different name.

**Never paste a key or token into a chat, an email or a file here. Keys go only in GitHub's Secrets page.**

## Part 1. Put the bot on GitHub (about 15 minutes)

1. Create a free account at github.com and make a new **Public** repository called `life-in-bangalore-bot`.
   It must be public because Instagram fetches the picture from it. Secrets stay hidden, but anyone can see the code, cards and list of posts.
2. Unzip the file you downloaded. In the repository choose **Add file > Upload files**, drag in everything from inside the folder (including the `fonts` folder), and press **Commit changes**.
3. Choose **Add file > Create new file**. Type this exact name: `.github/workflows/daily.yml`
   Open `daily.yml` from your folder in Notepad or TextEdit, copy all of it into the box, and commit.
4. Open `config.json`, press the pencil and set `start_date` to the day you will go live. The bot posts stories published on or after that date, oldest first, one a day.
5. Open the **Actions** tab > **Daily post** > **Run workflow**, leave it on **preview**, and run it.
   When it finishes, open `TODAY.md` to see the card and texts. Nothing is posted.
   If it says there is no unposted story, set `start_date` to an earlier date and run it again.

Where keys go: **Settings > Secrets and variables > Actions**. It has a **Secrets** tab and a **Variables** tab.

## Part 2. LinkedIn

1. At linkedin.com/developers, create an app. LinkedIn asks for a company Page to link it to; a simple "Life in Bangalore" Page works. Posts still go to your own profile.
2. On the app's **Products** tab, add **Share on LinkedIn** and **Sign In with LinkedIn using OpenID Connect**.
3. Open LinkedIn's **OAuth token generator** (under Docs and tools), choose your app, tick `openid`, `profile` and `w_member_social`, and create the token.
4. In GitHub add the secret `LINKEDIN_TOKEN`, and the variable `LINKEDIN_TOKEN_DATE` with today's date like `2026-12-29`.

The token lasts 60 days. In the last week GitHub emails you each day. Repeat steps 3 and 4 to renew.

## Part 3. Go live

1. Actions > Daily post > Run workflow > **post**. This makes one real post now.
2. If it looks right, change `"live": false` to `"live": true` in `config.json`. The daily 7:30 AM IST posts start the next morning.

To pause at any time, change it back to `false`.

## Part 4. X (Twitter)

1. At developer.x.com, sign in, create an app and buy a small amount of credit. Set a spending limit if it offers one.
2. In the app's authentication settings choose **Read and write** first, then generate the keys.
3. Add four secrets: `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_SECRET`.

X charges $0.015 for a post, or $0.20 if it contains a link. The bot leaves the link out, and the card shows your blog address. To include it, set `"x_include_link": true`.

## Part 5. Facebook and Instagram

This is the longest part.

1. Create a Facebook **Page** for the blog. Switch Instagram to a **Creator** or **Business** account and link it to that Page.
2. At developers.facebook.com, create an app and add the use cases for managing Pages and for Instagram.
3. In **Graph API Explorer**, choose your app and create a user token with: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`, `business_management`.
4. Paste that token into Meta's **Access Token Debugger** and press **Extend Access Token**. Copy the long one.
5. Back in the Explorer, use the long token and run `me/accounts?fields=name,id,access_token,instagram_business_account`. Note the Page `id`, the Page `access_token`, and the `id` inside `instagram_business_account`.
6. In GitHub add the secret `META_PAGE_TOKEN` (the Page access token) and the variables `FACEBOOK_PAGE_ID` and `INSTAGRAM_USER_ID`.
7. After the first post, look at your Page while **logged out**. If the post is missing, your Meta app is still in development mode. Switch it to Live (it will ask for a privacy policy link). Meta may ask for an app review.

The Page token normally has no end date, but changing your Facebook password cancels it. Then repeat steps 3 to 6.

## WhatsApp Status and Pinterest

These two are by hand. Each morning, open `TODAY.md` in the repository on your phone, save the picture and copy the text.
Pinterest can be added to the bot after Pinterest approves a developer app for public pins.

## If something goes wrong

GitHub emails you when a run has a problem. Open the run and read the lines under **ATTENTION**.

- **failed**: nothing was posted there. Fix the cause, then Run workflow > **retry**. Only the failed platforms are tried again.
- **may or may not have posted**: look at that page yourself. The bot will not try again, so you never get a double post.

GitHub's timer is sometimes late, so the bot wakes at 7:07 and waits until 7:30. On a slow morning the post can go out after 7:30, and very rarely a day can be skipped.
