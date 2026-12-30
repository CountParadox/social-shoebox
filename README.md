# Social Shoebox

Browse your Instagram and Facebook backups on your own server: posts, stories, messages, photos, likes and
everything else Meta puts in an export.

Meta can send you an export every day. Each one holds only what is new since the last, so a year of backups is
hundreds of folders of JSON. Social Shoebox reads all of them and shows one merged view.

![Posts by month](docs/posts.png)

| Messages | On a phone |
| --- | --- |
| ![A conversation](docs/messages.png) | ![A conversation on a phone](docs/phone.png) |

Everyone and everything in these pictures is made up.

## What it does

- **Posts and stories** by month, with captions, places, carousels and video.
- **Messages** as conversations, end-to-end encrypted Messenger chats included, with photos, videos, voice messages, shared posts, reactions and calls. Jump to a
  month, or search inside one conversation.
- **One account at a time.** Switch between accounts at the top of the page, or show all of them together.
- **Media**: every photo, video and voice message in one place, each linked to the message or post it came from. The
  Media button in a conversation shows everything sent in that one.
- **Activity**: likes, comments, followers, saved posts, searches, logins and every other file in the export. A file
  it has never seen before still shows up, as a labelled list.
- **Search** across all of it, by any part of a word, in any language.
- **New exports appear by themselves.** Full and daily exports merge without duplicates.
- **Things you deleted later stay**, because an older export still has them.

## Your exports stay private

- Exports are only ever read. Mount them read-only, as the Compose file here does.
- There is always a login. It won't start without a password.
- The page loads nothing from anywhere else, and a content security policy enforces that. There is no tracking.
  Links to Instagram and other sites open only when you click them.
- The data folder holds an index with a copy of your message text, plus small pictures of your photos and videos, and
  playable copies of the few videos your browser couldn't show. Treat it as privately as
  the exports. You can delete it at any time and it will be rebuilt.
- It speaks plain HTTP. Keep it on your home network, or put it behind a reverse proxy with HTTPS and set
  `SHOEBOX_SECURE_COOKIE=true`.

## Run it

You need exports in **JSON** format, unpacked, in one folder. In Meta's Accounts Center, choose *Export your
information*, then JSON. Subfolders are fine:

```
social-media/
├── instagram/
│   ├── instagram-yourname-2026-01-01-AbCd1234/
│   └── instagram-yourname-2026-01-02-EfGh5678/
└── facebook/
    └── facebook-yourname-2026-01-02-IjKl9012/
```

### Encrypted Messenger chats

Meta leaves end-to-end encrypted chats out of the normal export. Messenger has a separate download for them, in its
settings for encrypted chats. Unpacked, it is a folder with one JSON file for each chat and a `media` folder. Put it
anywhere under your exports folder, under any name.

It joins the Facebook account that belongs to the same person, and each chat continues the one with the same people in your
Facebook export. Without a Facebook export it is an account of its own.

### Start it

With Docker Compose:

```sh
git clone https://github.com/CountParadox/social-shoebox
cd social-shoebox
mkdir data && sudo chown 99:100 data
# Put a password of 8 or more characters on the first line of password.txt, readable by user 99
SHOEBOX_EXPORTS_DIR=/path/to/social-media docker compose up -d --build
```

Then open port 8080 and sign in as `admin`.

If some exports are in another folder, mount it beside the first one with a `docker-compose.override.yml`:

```yaml
services:
  shoebox:
    volumes:
      - /path/to/messenger-download:/exports/messenger:ro
```

To look around with made-up data first:

```sh
python3 -m shoebox demo ./exports
```

Without Docker it needs only Python 3.11 or later. Two extras are optional: Pillow makes the photo
previews, and ffmpeg makes still pictures for videos and playable copies of formats such as HEVC that some browsers can't
show. The Docker image has both.

```sh
SHOEBOX_EXPORTS=./exports SHOEBOX_DATA=./data SHOEBOX_PASSWORD_FILE=./password.txt python3 -m shoebox
```

## Settings

| Variable | Default | What it sets |
| --- | --- | --- |
| `SHOEBOX_USER` | `admin` | Sign-in name |
| `SHOEBOX_PASSWORD_FILE` | | File whose first line is the password |
| `SHOEBOX_PASSWORD` | | The password itself, if you'd rather not use a file |
| `SHOEBOX_EXPORTS` | `/exports` | Folder with the exports |
| `SHOEBOX_DATA` | `/data` | Folder for the index and previews |
| `SHOEBOX_SCAN_MINUTES` | `60` | How often to look for new exports; `0` for only at start |
| `SHOEBOX_SECURE_COOKIE` | `false` | Set to `true` when you use HTTPS |
| `SHOEBOX_PORT` | `8080` | Port to listen on |

The Compose file also reads `SHOEBOX_EXPORTS_DIR`, `SHOEBOX_DATA_DIR`, `SHOEBOX_PASSWORD_PATH`, `SHOEBOX_BIND`,
`SHOEBOX_HOST_PORT`, `SHOEBOX_UID`, `SHOEBOX_GID` and `TZ`.

To check that everything arrived, run `python3 -m shoebox check` where it runs (in Docker:
`docker exec social-shoebox python -m shoebox check`). It compares the exports with the index and prints counts only.
If something isn't read as it should be, `python3 -m shoebox layout FOLDER` describes the files without any names or text,
so you can put the result in an issue.

## What it doesn't do

- It doesn't read exports in HTML format, or ones still in a ZIP file.
- Likes and saved posts are links. Meta doesn't include other people's photos in your export.
- If you change your Instagram username, later exports show as a second account.
- Emptying a folder that held exports doesn't remove them from the view, because an unmounted share looks the same. Delete
  the folder itself, or the index in the data folder.
- Meta changes the format without notice. Files that can't be read are listed on the Backups page.

## How it works

Plain Python and SQLite, with no framework and no build step.

- `shoebox/readers/` has one reader per service. Each turns an export into the same few events: threads, messages,
  posts and records.
- `shoebox/indexer.py` merges those events, oldest export first.
- `shoebox/api.py` and `shoebox/server.py` answer the page in `shoebox/static/`.

Run the tests with `python3 -m unittest discover tests`. They use only the made-up exports from `shoebox/demo.py`. Please
don't put real export data in an issue or a test.

## Credits

[meta-export-viewer](https://github.com/porteightyeighty/meta-export-viewer) and
[fb-data-viewer](https://github.com/pwgreco/fb-data-viewer) show one export at a time and are worth a look if that is what
you need. No code was taken from either.

MIT licence. Not affiliated with Meta. Instagram, Facebook and Messenger are trademarks of Meta Platforms, Inc.
