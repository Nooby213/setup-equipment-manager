# CheckBoard (setup-equipment-manager)

설비 호기별 셋업 체크리스트와 문제사항을 기록하고 일일 보고서를 자동으로 만드는 웹 앱입니다.
PC에서는 3단 화면, 폰에서는 카드 화면으로 보입니다.

- 백엔드: FastAPI, SQLAlchemy, Alembic (`backend/`)
- 프런트엔드: React, TypeScript, Vite, TanStack Query (`frontend/`)
- DB: 배포는 PostgreSQL(Neon), 내 PC에서 개발할 때는 SQLite. 사진도 DB에 저장합니다.

> 실제 설비 정보, `data.json`, 현장 사진은 이 저장소에 올리지 마세요.

## Render + Neon에 배포

1. Neon에서 프로젝트의 **Connect**를 눌러 `postgresql://...` 주소를 복사합니다.
2. Render에서 **New > Blueprint**를 누르고 이 저장소를 선택합니다. `render.yaml`을 읽어 설정이 채워집니다.
3. 값을 묻는 칸에 입력합니다.
   - `DATABASE_URL`: 1번에서 복사한 주소
   - `ADMIN_USERNAME`: 로그인할 아이디
   - `ADMIN_PASSWORD`: 10자 이상의 비밀번호
4. 배포가 끝나면 `https://....onrender.com` 주소로 PC와 폰에서 접속합니다.

테이블은 서버가 시작할 때 자동으로 만들어집니다. `ADMIN_*` 값은 관리자가 없을 때만 쓰입니다.

무료 요금제에서 알아 둘 점:

- 15분 동안 접속이 없으면 Render 서버가 쉬고, 다음 접속 때 약 1분 걸립니다.
- Neon 무료 용량은 1GB입니다. 사진은 긴 변 2000px JPG로 줄여 저장합니다.

## 내 PC에서 실행

```bash
cp .env.example .env            # 아이디와 비밀번호를 바꾸세요

cd backend
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:create_app --factory --reload

cd frontend                     # 다른 터미널에서
npm install
npm run dev                     # http://localhost:5173
```

## 계정과 초대

- 로그인 화면에서 아이디, 이름(닉네임), 비밀번호로 가입합니다. 가입하면 누구나 자기 설비를 만들고 관리합니다.
- 설비를 만든 사람(소유자)이 **설비 셋업**에서 호기를 열고 **+ 초대**를 눌러 아이디나 이름으로 초대합니다. 권한은 `보기와 수정`, `보기만` 중에 고릅니다.
- 초대는 설비(M2 등) 단위입니다. 초대받지 않은 설비는 관리자에게도 보이지 않습니다. 설비 이름 변경, 삭제와 초대는 소유자만 합니다.
- 관리자는 관리자에게만 보이는 **회원관리** 메뉴에서 임시 비밀번호를 정해 주거나 계정을 삭제하고, 다른 회원을 관리자로 지정하거나 해제합니다. 첫 관리자는 `ADMIN_USERNAME`, `ADMIN_PASSWORD`로 만듭니다. 계정을 삭제하면 그 사람이 만든 설비도 함께 삭제됩니다.
- 초대받으면 로그아웃 옆 종에 알림이 뜹니다. 호기 화면에는 지금 같이 보고 있는 사람이 표시됩니다.
- 일일 보고서의 근무 시간과 직접 수정한 내용은 사람마다 따로 저장합니다.
- 여러 명이 같은 문제 기록을 고치면, 나중에 저장하는 사람에게 먼저 저장된 내용을 보여 주고 덮어쓸지 묻습니다.
- 더 가입받지 않으려면 환경 변수 `ALLOW_SIGNUP=false`를 넣습니다.

비밀번호를 잊었으면 `.env`에 `DATABASE_URL`을 넣고 `backend`에서 실행합니다.

```bash
python -m app.cli set-password <아이디>
```

## 화면 공유

**화면 공유** 메뉴에서 설비를 고르고 **내 화면 공유**를 누르면, 그 설비에 초대된 사람이 PC나 폰에서 볼 수 있습니다.
보기 전용이고 원격 조작은 없습니다. 공유는 PC 브라우저에서만 시작할 수 있고, `보기만` 권한은 볼 수만 있습니다.

영상은 브라우저끼리 직접 주고받으며(WebRTC) 서버와 DB를 거치거나 저장되지 않습니다. 한 화면은 5명까지 볼 수 있습니다.

### Cloudflare 중계 (선택)

회사망처럼 직접 연결이 안 되는 곳에서는 Cloudflare Realtime TURN이 영상을 중계합니다. 키가 없으면 직접 연결만 시도합니다.

1. Cloudflare 대시보드에서 **Realtime > TURN Server**를 열고 TURN 키를 만듭니다.
2. 키 ID와 API 토큰을 복사합니다. 토큰은 만들 때 한 번만 보입니다.
3. Render의 **checkboard > Environment**에 `TURN_KEY_ID`와 `TURN_KEY_API_TOKEN`으로 넣고 저장합니다.

매달 1,000GB까지 무료이고 그 뒤로는 1GB에 $0.05입니다. 보는 화면 아래에 `직접 연결`인지 `Cloudflare 중계`인지 표시됩니다.
키는 서버에만 있고 브라우저에는 12시간짜리 임시 인증 정보만 보냅니다.

## 기존 WPF 데이터 가져오기

설정 화면에서 `data.json`을 선택한 뒤 `photos` 폴더의 사진을 전부 선택합니다.
이미 있는 호기는 건너뛰므로 다시 실행해도 기록이 겹치지 않습니다. 기존 템플릿이 바뀌는 파일이면 바꿀지 먼저 물어봅니다.

## 설비별 템플릿 파일

템플릿 화면에서 설비를 고르고 **내보내기**를 누르면 그 설비의 템플릿만 `data.json`과 같은 형식으로 저장됩니다.
**가져오기**에서 그 파일이나 `data.json`을 고르면 현재 템플릿이 파일 내용으로 바뀝니다.

템플릿을 고쳐도 기존 호기는 그대로입니다. **호기에 반영**에서 호기를 고르고 바뀌는 항목을 확인한 뒤 적용합니다.
템플릿에서 빠진 항목은 체크나 문제 기록이 없을 때만 삭제합니다.

## 테스트

```bash
cd backend && pytest
cd frontend && npm run lint && npm run build
```

`TEST_DATABASE_URL`을 주면 PostgreSQL로 테스트합니다. **그 DB의 내용은 모두 지워지므로 실제 주소를 넣지 마세요.**

모델을 바꾸면 `backend`에서 `alembic revision --autogenerate -m "설명"`으로 마이그레이션을 만듭니다.
