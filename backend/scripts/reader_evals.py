"""Exercise the live routine and its scoped API with the fake user only."""

import argparse
import asyncio
import json
import logging
import time
from pathlib import Path

import httpx

from .chat_latency import observe, report, send
from .eval_user import CONFIG, PROD, TOKEN_PATH, credential, is_cs
from .mcp_smoke import connect

# Public CS and programming posts for the deterministic harness. These are imported
# only into the eval account. The real routine chooses its own sources.
HARNESS_URLS = [
    "https://jvns.ca/blog/2022/08/05/some-dns-questions/",
    "https://jvns.ca/blog/2021/12/04/how-to-use-dig/",
    "https://jvns.ca/blog/2022/02/16/dns-lookup-functions/",
    "https://jvns.ca/blog/2023/06/21/resolving-a-domain-in-a-browser/",
    "https://jvns.ca/blog/2023/05/26/what-is-a-reverse-proxy/",
    "https://jvns.ca/blog/2018/09/01/some-networking-tools/",
    "https://jvns.ca/blog/2024/07/22/what-makes-dns-so-hard/",
    "https://danluu.com/perf-tracing/",
    "https://danluu.com/cache-incidents/",
    "https://danluu.com/slow-device/",
    "https://danluu.com/simple-architectures/",
    "https://danluu.com/integer-overflow/",
    "https://danluu.com/async/",
    "https://danluu.com/term-latency/",
    "https://danluu.com/file-consistency/",
    "https://danluu.com/2c-fast/",
    "https://danluu.com/branch-prediction/",
    "https://danluu.com/memory-fences/",
    "https://www.paulgraham.com/icad.html",
    "https://www.paulgraham.com/avg.html",
    "https://www.paulgraham.com/gh.html",
    "https://www.paulgraham.com/hp.html",
    "https://www.paulgraham.com/hamming.html",
    "https://www.paulgraham.com/pypar.html",
    "https://www.paulgraham.com/road.html",
    "https://martinfowler.com/articles/refactoring-2nd-ed.html",
    "https://martinfowler.com/articles/continuousIntegration.html",
    "https://martinfowler.com/bliki/StranglerFigApplication.html",
    "https://martinfowler.com/articles/patterns-of-distributed-systems/",
    "https://martinfowler.com/articles/microservice-testing/",
    "https://martinfowler.com/articles/itsNotJustStandingUp.html",
    "https://simonwillison.net/2024/May/29/training-not-chatting/",
    "https://lilianweng.github.io/posts/2018-06-24-attention/",
    "https://lilianweng.github.io/posts/2021-07-11-diffusion-models/",
    "https://lilianweng.github.io/posts/2018-04-08-policy-gradient/",
    "https://lilianweng.github.io/posts/2021-05-31-contrastive/",
    "https://lilianweng.github.io/posts/2023-01-27-the-transformer-family-v2/",
    "https://lilianweng.github.io/posts/2020-10-29-odqa/",
    "https://lilianweng.github.io/posts/2019-05-05-domain-randomization/",
]


async def collection(call, uid=None):
    entries = []
    cursor = None
    args = {"user_id": uid} if uid is not None else {}
    while True:
        data = await call("list_articles", cursor=cursor, limit=100, **args)
        entries.extend(data["items"])
        cursor = data["next_cursor"]
        if cursor is None:
            return {a["id"]: a for a in entries}


async def exercise(call, callback, msg, case, liked, candidates):
    scope = {k: msg[k] for k in ("message_id", "chat_id")}

    async def status(text):
        (
            await callback.post(
                "/api/chat/status", json={**scope, "stage": "working", "text": text}
            )
        ).raise_for_status()

    (await callback.post("/api/chat/status", json={**scope, "stage": "awake"})).raise_for_status()
    await status("Reading your likes and removals")
    signals = await call("get_user_signals", limit=100)
    active = await collection(call)
    liked_ids = {a["article_id"] for a in signals["likes"]}
    hold = set(active)
    detail = {}
    if case == "c":
        await status("Looking up other work by " + liked["author"])
        found = await call(
            "discover_author_articles", author=liked["author"], url=liked["url"], limit=8
        )
        urls = [a["url"] for a in found[:4]]
        if urls:
            detail["display"] = await call(
                "display_articles_in_chat", urls=urls, note="Other work by " + liked["author"]
            )
        reply = "I found " + str(len(urls)) + " public articles by " + liked["author"] + "."
    else:
        removed = {r["url"] for r in signals["removed"]}
        if case == "b":
            await status("Removing articles outside your likes")
            detail["remove"] = await call(
                "remove_articles",
                article_ids=sorted(hold - liked_ids),
                reason="Keep only the eval user's liked articles",
            )
            removed.update(r["url"] for aid, r in active.items() if aid not in liked_ids)
            hold = liked_ids
        goal = len(active) + 10 if case == "a" else 20
        candidates = list(dict.fromkeys(candidates + HARNESS_URLS))
        seen = {a["url"] for a in active.values()} | removed
        candidates = [url for url in candidates if url not in seen]
        detail["imports"] = []
        await status("Importing public computer science articles")
        while len(hold) < goal and candidates:
            size = min(goal - len(hold), len(candidates), 8)
            imported = await call("add_articles_bulk", urls=candidates[:size])
            del candidates[:size]
            detail["imports"].extend(imported)
            hold.update(r["article_id"] for r in imported if r.get("added_to_collection"))
        reply = f"Your eval library has {len(hold)} active articles."
    (await callback.post("/api/chat/reply", json={**scope, "reply": reply})).raise_for_status()
    return detail


async def run(args):
    master = credential(CONFIG / "shared-secret")
    device = credential(args.token_file)
    async with (
        httpx.AsyncClient(
            base_url=args.base, headers={"Authorization": "Bearer " + device}, timeout=45
        ) as api,
        connect(args.base, master) as (owner, admin),
    ):
        profile = (await api.get("/api/me")).raise_for_status().json()
        if profile["is_admin"] or profile["display_name"] != "Eval Test User":
            raise RuntimeError("Expected the non-admin fake eval user")
        uid = profile["id"]
        signals = await owner("get_user_signals", user_id=uid, limit=100)
        initial = await collection(owner, uid)
        liked_rows = [
            {**a, "author": initial.get(a["article_id"], {}).get("author")}
            for a in signals["likes"]
        ]
        preferred = ["Julia Evans", "Dan Luu", "Lilian Weng", "Paul Graham"]
        liked = next(
            (a for author in preferred for a in liked_rows if a.get("author") == author), None
        )
        if not liked:
            liked = next(a for a in liked_rows if a.get("author"))
        prompts = {
            "a": "scrape 10 more articles, this time more like " + liked["title"],
            "b": "delete all articles except the ones I've liked so far, and re-scrape until you reach 20 articles, "
            "which should mostly be CS, like the articles I've liked",
            "c": "Do you think I'd like other work from " + liked["author"] + "?",
        }
        rows = []
        output = []
        for case in args.cases:
            before = await collection(owner, uid)
            text = prompts[case]
            print("Eval", case, "before", sorted(before), "prompt", text, flush=True)
            harness_evidence = None
            if args.harness:
                started = time.monotonic()
                stub = (
                    (await admin.post("/api/eval/harness", json={"text": text}))
                    .raise_for_status()
                    .json()
                )
                token = stub.pop("mcp_token")
                async with connect(args.base, token) as (scoped, callback):
                    found = (
                        await scoped(
                            "discover_author_articles",
                            author=liked["author"],
                            url=liked["url"],
                            limit=50,
                        )
                        if case == "a"
                        else []
                    )
                    candidates = [r["url"] for r in found]
                    harness_evidence = await exercise(
                        scoped, callback, stub, case, liked, candidates
                    )
                row = await observe(api, stub, started, 5)
            else:
                row = await send(api, text, args.wait)
            after = await collection(owner, uid)
            added = [after[i] for i in sorted(after.keys() - before.keys())]
            removed = sorted(before.keys() - after.keys())
            likes = {a["article_id"] for a in liked_rows}
            recent_signals = await owner("get_user_signals", user_id=uid, limit=100)
            tombstones = {a["article_id"] for a in recent_signals["removed"]}
            semantic = await owner("search_articles", query=liked["title"], limit=100, user_id=uid)
            scores = {a["id"]: a["similarity"] for a in semantic}
            for a in added:
                a["similarity_to_liked_title"] = scores.get(a["id"])
            evidence = {
                "case": case,
                "harness": args.harness,
                "prompt": text,
                "before_ids": sorted(before),
                "after_ids": sorted(after),
                "delta": len(after) - len(before),
                "added": added,
                "removed": removed,
                "liked_ids": sorted(likes),
                "liked_kept": likes <= after.keys(),
                "tombstones": sorted(tombstones),
                "tombstones_active": sorted(tombstones & after.keys()),
                "cs_count": sum(is_cs(a) for a in after.values()),
                "final_titles_tags": [
                    {"id": a["id"], "title": a["title"], "tags": a.get("tags")}
                    for a in after.values()
                ],
                "stage": row["stage"],
                "cards": row["cards"],
                "message_id": row["message_id"],
                "trail": {
                    key: row[key]
                    for key in (
                        "created_at",
                        "received_at",
                        "awake_at",
                        "first_mcp_at",
                        "working_events",
                        "replied_at",
                        "delivery_attempts",
                        "error",
                    )
                },
                "harness_evidence": harness_evidence,
            }
            rows.append(row)
            output.append(evidence)
            args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
            print(
                "Eval",
                case,
                "after",
                sorted(after),
                "delta",
                evidence["delta"],
                "CS",
                evidence["cs_count"],
                "cards",
                len(row["cards"]),
                "stage",
                row["stage"],
                flush=True,
            )
        report(rows)


if __name__ == "__main__":
    logging.disable(logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=PROD)
    parser.add_argument("--cases", nargs="+", choices=["a", "b", "c"], default=["a", "b", "c"])
    parser.add_argument("--wait", type=float, default=620)
    parser.add_argument("--harness", action="store_true")
    parser.add_argument("--token-file", type=Path, default=TOKEN_PATH)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
