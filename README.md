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

테이블은 서버가 시작할 때 자동으로 만들어집니다. `ADMIN_*` 값은 계정이 하나도 없을 때만 쓰입니다.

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

## 계정

앱의 설정 화면에서 비밀번호를 바꿀 수 있습니다. 비밀번호를 잊었거나 계정을 추가하려면
`.env`에 `DATABASE_URL`을 넣고 `backend`에서 실행합니다. 모든 계정은 같은 데이터를 봅니다.

```bash
python -m app.cli set-password <아이디>
```

## 기존 WPF 데이터 가져오기

설정 화면에서 `data.json`을 선택한 뒤 `photos` 폴더의 사진을 전부 선택합니다.
이미 있는 호기는 건너뛰므로 다시 실행해도 기록이 겹치지 않습니다.

## 테스트

```bash
cd backend && pytest
cd frontend && npm run lint && npm run build
```

`TEST_DATABASE_URL`을 주면 PostgreSQL로 테스트합니다. **그 DB의 내용은 모두 지워지므로 실제 주소를 넣지 마세요.**

모델을 바꾸면 `backend`에서 `alembic revision --autogenerate -m "설명"`으로 마이그레이션을 만듭니다.
