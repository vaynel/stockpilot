# Swagger UI

`swagger-ui-dist` 5.17.14의 `swagger-ui-bundle.js`, `swagger-ui.css`, `LICENSE`다 (Apache-2.0). `/api/docs`가 이 파일로 뜬다.

서버의 보안 헤더가 다른 주소의 스크립트를 막으므로 CDN을 쓰지 않고 여기에 둔다. 버전을 올릴 때는 아래 명령으로 받아 두 파일을 바꾼다.

```bash
npm pack swagger-ui-dist@<버전>
tar xzf swagger-ui-dist-<버전>.tgz
cp package/swagger-ui-bundle.js package/swagger-ui.css package/LICENSE backend/app/static/swagger/
```
