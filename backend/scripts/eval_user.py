"""Provision and seed the isolated reader account using existing articles."""

import argparse
import os
import secrets
from pathlib import Path

import httpx

PROD = "https://backend-production-cbc05716.up.railway.app"
CONFIG = Path.home() / ".config/medium-that-isnt-slop"
TOKEN_PATH = CONFIG / "eval-user-token"
CS_TAGS = {"computer-science", "programming", "networking", "technology", "ai", "security"}


def credential(path):
    if path.stat().st_mode & 0o077:
        raise RuntimeError("Credential file must be owner-only")
    return path.read_text().strip()


def client(base, path):
    return httpx.Client(
        base_url=base,
        headers={"Authorization": "Bearer " + credential(path)},
        timeout=45,
        trust_env=False,
    )


def write_new_token(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "w") as out:
        out.write(secrets.token_urlsafe(32) + "\n")


def items(api, path, key="items"):
    cursor = None
    while True:
        data = api.get(path, params={"cursor": cursor} if cursor else {}).raise_for_status().json()
        yield from data[key]
        cursor = data.get("next_cursor")
        if not cursor:
            break


def is_cs(row):
    return bool(CS_TAGS.intersection(row.get("tags", [])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["provision", "seed", "reset", "snapshot"])
    parser.add_argument("--base", default=PROD)
    parser.add_argument("--token-file", type=Path, default=TOKEN_PATH)
    args = parser.parse_args()
    if args.command == "snapshot":
        with client(args.base, args.token_file) as device:
            print("Active IDs:", sorted(a["id"] for a in items(device, "/api/articles")))
        return
    write_new_token(args.token_file)
    with client(args.base, CONFIG / "shared-secret") as admin:
        row = admin.post("/api/eval/account", json={"device_token": credential(args.token_file)})
        print("Provision result:", row.status_code)
        uid = row.raise_for_status().json()["user_id"]
        print("Eval user ID:", uid)
        if args.command == "provision":
            return
        if args.command == "reset":
            admin.put("/api/eval/seed", json={"article_ids": []}).raise_for_status()
            print("Active IDs: []")
            return
        catalog = list(items(admin, "/api/eval/catalog"))
        cs = [a for a in catalog if is_cs(a)]
        other = [a for a in catalog if not is_cs(a)]
        if len(cs) < 4 or len(other) < 2:
            raise SystemExit("Seed needs four CS articles and two other articles")
        likes = sorted(cs, key=lambda a: (not bool(a.get("author")), a["id"]))[:5]
        dislikes = other[:2]
        chosen = list(
            {a["id"]: a for a in likes + dislikes + other[:8] + cs[:18] + catalog}.values()
        )[:25]
        ids = [a["id"] for a in chosen]
        admin.put("/api/eval/seed", json={"article_ids": ids}).raise_for_status()
    with client(args.base, args.token_file) as device:
        for entries, value, comment in (
            (likes, 1, "I like concrete explanations of how software and computing systems work."),
            (dislikes, -1, "I am looking for computer science and programming topics."),
        ):
            for a in entries:
                device.put(
                    f"/api/articles/{a['id']}/reaction", json={"value": value, "comment": comment}
                ).raise_for_status()
    print("Seeded IDs:", sorted(ids))
    for name, entries in [("Liked", likes), ("Disliked", dislikes)]:
        print(name, [(a["id"], a["title"], a.get("author")) for a in entries])


if __name__ == "__main__":
    main()
