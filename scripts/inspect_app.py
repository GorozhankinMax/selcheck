"""Local read-only SelCheck client. No Telegram session or desktop control needed."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".env.inspection-local"
PUBLIC = ROOT / "artifacts" / "inspection-setup.txt"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "snapshot"])
    parser.add_argument("--start", help="ISO timestamp, inclusive")
    parser.add_argument("--end", help="ISO timestamp, exclusive")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts" / "inspection-snapshot.json")
    args = parser.parse_args()
    if args.command == "init":
        # Exclusive creation: rerunning never invalidates an already activated key.
        try:
            with PRIVATE.open("x", encoding="utf-8") as f:
                f.write(json.dumps({"base_url": "https://selcheck-production.up.railway.app", "key": secrets.token_urlsafe(48)}))
        except FileExistsError:
            pass
        config = json.loads(PRIVATE.read_text(encoding="utf-8"))
        PUBLIC.parent.mkdir(parents=True, exist_ok=True)
        PUBLIC.write_text("SELCHECK_INSPECTION_KEY_HASH=" + hashlib.sha256(config["key"].encode()).hexdigest() + "\n", encoding="utf-8")
        print(f"Ключ сохранен локально: {PRIVATE}\nВ Railway добавьте строку из: {PUBLIC}\nСам ключ в чат не отправляйте.")
        return
    if not args.start or not args.end:
        parser.error("snapshot requires --start and --end")
    config = json.loads(PRIVATE.read_text(encoding="utf-8"))
    base = config["base_url"].rstrip("/")
    target = urlsplit(base)
    if target.username or target.password or target.query or target.fragment or target.path or (
        target.scheme != "https" and not (target.scheme == "http" and target.hostname in ("localhost", "127.0.0.1"))
    ):
        raise ValueError("base_url must be an HTTPS origin (or local test server)")
    request = Request(base + "/api/inspection/snapshot?" + urlencode({"start": args.start, "end": args.end}),
                      headers={"X-SelCheck-Inspection-Key": config["key"], "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=120) as response:
            data = json.load(response)
    except HTTPError as e:
        raise RuntimeError(f"SelCheck HTTP {e.code}; проверьте публикацию и активацию ключа") from None
    except URLError:
        raise RuntimeError("SelCheck недоступен по сети") from None
    if data.get("schema_version") != 1 or data.get("completeness", {}).get("truncated") is not False:
        raise RuntimeError("Неполный или неизвестный формат снимка")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"saved": str(args.output), "period": data["period"], "counts": data["completeness"]["counts"],
                      "total": data["computed"]["report"]["total"]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
