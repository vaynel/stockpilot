"""Writes API 정의서.md from the routes of the running code, with the Korean text kept here. Fails when a route has no text."""
import inspect, re, sys
from datetime import date
from app.main import app

from app.apidoc import GROUPS, R, codes_of, endpoints, group_of, summary_of  # noqa: E402

STATUS = {"201": "만듦", "200": "성공", "204": "성공, 본문 없음", "202": "받음, 뒤에서 실행"}
WRITE_CODES = "`read_only`(조회 전용 계정), `cross_site_request`(다른 사이트에서 온 요청)"


def field_rows(schema: dict, spec: dict) -> list[str]:
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    rows = []
    for name, prop in schema.get("properties", {}).items():
        if "$ref" in prop:
            inner = spec["components"]["schemas"][prop["$ref"].split("/")[-1]]
            kind = "객체(" + ", ".join(f"`{k}`" for k in inner.get("properties", {})) + ")"
        else:
            options = prop.get("anyOf", [prop])
            kind = ", ".join(sorted({(o.get("format") or o.get("type") or "객체") for o in options if o.get("type") != "null"})) or "값"
        limits = [f"{label} {prop[key]}" for key, label in (("minLength", "최소 길이"), ("maxLength", "최대 길이"), ("exclusiveMinimum", "초과"), ("minimum", "이상"), ("maximum", "이하")) if key in prop]
        need = "필수" if name in schema.get("required", []) else "선택"
        if "default" in prop and prop["default"] not in (None, "", [], {}):
            limits.append(f"기본값 `{str(prop['default']).lower() if isinstance(prop['default'], bool) else prop['default']}`")
        rows.append(f"| `{name}` | 본문 | {kind} | {need} | {', '.join(limits)} |")
    return rows


def main(commit, out):
    spec = app.openapi()
    functions = endpoints(app)
    routes = [(m.upper(), p) for p, ops in spec["paths"].items() for m in ops]
    assert sorted(f"{m} {p[4:]}" for m, p in routes) == sorted(R), set(f"{m} {p[4:]}" for m, p in routes) ^ set(R)
    lines = open(sys.path[0] + "/api_head.md").read().replace("{COMMIT}", commit).replace("{DATE}", date.today().isoformat()).replace("{COUNT}", str(len(routes))).rstrip().split("\n") + [""]
    lines += ["## 목록", "", "| 방법 | 경로 | 하는 일 |", "| --- | --- | --- |"]
    grouped = {title: [] for title, _ in GROUPS}
    for method, path in routes:
        short = path[4:]
        title = group_of(short)
        grouped[title].append((method, path))
    for title, _ in GROUPS:
        for method, path in grouped[title]:
            lines.append(f"| {method} | [`{path}`](#{(method + ' ' + path).lower().replace(' ', '-').replace('/', '').replace('{', '').replace('}', '')}) | {summary_of(R[method + ' ' + path[4:]][0])} |")
    lines.append("")
    for title, _ in GROUPS:
        lines += [f"## {title}", ""]
        for method, path in grouped[title]:
            what, answer, notes = R[method + " " + path[4:]]
            op = spec["paths"][path][method.lower()]
            ok = next(code for code in op["responses"] if code.startswith("2"))
            lines += [f"### {method} {path}", "", what, ""]
            rows = [f"| `{p['name']}` | {'경로' if p['in'] == 'path' else '쿼리'} | {p['schema'].get('format') or p['schema'].get('type') or ', '.join(sorted({o.get('type', '') for o in p['schema'].get('anyOf', []) if o.get('type') != 'null'}))} | {'필수' if p.get('required') else '선택'} | |" for p in op.get("parameters", [])]
            body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
            if body:
                rows += field_rows(body, spec)
            if rows:
                lines += ["| 이름 | 위치 | 형식 | 필수 | 제한 |", "| --- | --- | --- | --- | --- |", *rows, ""]
            lines += [f"- **응답** `{ok}` ({STATUS[ok]}): {answer}"]
            codes = codes_of(functions[(method, path)]) if (method, path) in functions else []
            if codes:
                lines.append("- **오류**: " + ", ".join(codes))
            for note in notes:
                lines.append(f"- {note}")
            lines.append("")
    lines += open(sys.path[0] + "/api_tail.md").read().rstrip().split("\n") + [""]
    open(out, "w").write("\n".join(lines))
    print("routes", len(routes), "lines", len(lines))


if __name__ == "__main__":
    main(*sys.argv[1:3])
