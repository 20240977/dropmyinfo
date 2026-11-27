# DropMyInfo 설치·운영 안내

이 문서만 보고 새 Windows PC에 DropMyInfo를 설치하고 쓸 수 있도록 적었습니다. 모든 명령은 저장소 폴더에서 PowerShell로 실행합니다.

## 1. 준비물

| 항목 | 기준 | 확인 방법 |
|---|---|---|
| Windows | Windows 10 22H2 이상 또는 Windows 11 | `winver` |
| 메모리 | 16GB 이상 권장 | 작업 관리자 → 성능 |
| 디스크 | 이미지 약 8GB + 자료 크기의 2배 이상 여유 | 탐색기 |
| Docker Desktop | 4.x, WSL2 백엔드 | `docker version` |
| 브라우저 | Chrome 또는 Edge 최신판(폴더 연결에 파일 시스템 접근 API가 필요) | |

## 2. Docker Desktop과 WSL2 메모리

1. [Docker Desktop](https://www.docker.com/products/docker-desktop/)을 설치하고 "Use WSL 2 based engine"을 켭니다.
2. WSL2가 쓸 메모리를 10GB로 정합니다. `%UserProfile%\.wslconfig` 파일을 만들거나 고쳐 다음을 넣습니다.

   ```ini
   [wsl2]
   memory=10GB
   ```

3. PowerShell에서 `wsl --shutdown`을 실행한 뒤 Docker Desktop을 다시 켭니다.

메모리를 10GB보다 적게 주면 큰 자료를 색인할 때 DB(상한 2GB)나 임베딩 서비스가 강제로 종료될 수 있습니다.

## 3. 데이터 루트 정하기

DropMyInfo의 내부 자료(원본 보관본·DB·검색 색인·백업·로그)는 **데이터 루트** 한 폴더에 모입니다.

- **OneDrive 아래 폴더는 쓸 수 없습니다.** 동기화가 DB 파일을 망가뜨릴 수 있어 시작 전 검사가 막습니다. 바탕 화면·문서가 OneDrive에 연결된 PC라면 `D:\DropMyInfoData`처럼 동기화되지 않는 로컬 폴더를 고르세요.
- 검색하고 정리할 **사용자 자료**는 OneDrive 안에 있어도 됩니다. 이 제한은 내부 데이터 루트에만 적용됩니다.
- 비어 있는 폴더를 고르거나, 처음 실행할 때 폴더 선택 창에서 고릅니다(그 안에 `DropMyInfoData`가 만들어집니다).

## 4. 처음 설치

```powershell
git clone <저장소 주소> dropmyinfo
```

```powershell
cd dropmyinfo
```

임베딩 모델을 데이터 루트에 한 번 받습니다(약 1.1GB, 실행 중인 서비스는 인터넷을 쓰지 않습니다).

```powershell
uv run --with huggingface_hub python scripts/fetch_models.py D:\DropMyInfoData
```

시작합니다. 처음에는 이미지를 빌드하느라 10~20분 걸립니다.

```powershell
scripts\start.ps1 -DataRoot D:\DropMyInfoData
```

브라우저가 `http://127.0.0.1:17831`을 엽니다. 첫 화면에서 **DropMyInfo 시작**을 누르면 설치가 끝납니다. 이 주소는 이 PC에서만 열립니다(127.0.0.1 전용).

`uv`가 없으면 `winget install astral-sh.uv`로 설치합니다.

## 5. 매일 쓰기

| 하고 싶은 일 | 명령 |
|---|---|
| 시작(이미지가 이미 있으면 빠름) | `scripts\start.ps1 -NoBuild` |
| 멈춤(자료는 그대로) | `scripts\stop.ps1` |
| 상태 확인 | 앱의 설정 → 시스템 상태 |

데이터 루트는 `deploy\.env`에 기억되므로 두 번째부터는 `-DataRoot`를 생략해도 됩니다.

## 6. 업데이트

1. 앱 설정 → 백업·내보내기에서 **지금 백업**을 눌러 백업을 만듭니다.
2. 새 코드를 받고 다시 빌드해 시작합니다.

   ```powershell
   git pull
   ```

   ```powershell
   scripts\start.ps1
   ```

DB 구조가 바뀌는 업데이트라면 시작할 때 자동으로 백업을 하나 더 만든 뒤 마이그레이션합니다.

## 7. 복원

백업은 데이터 루트의 `backups\<이름>`에 있습니다(예: `20261126-174810`). 복원은 지금 DB 폴더를 `postgres.bak-<시각>`으로 옮겨 보존한 뒤 빈 DB에 백업을 넣고, 빠진 원본을 채웁니다. 지금 데이터는 지우지 않습니다.

```powershell
scripts\start.ps1 -Restore 20261126-174810
```

새 PC로 옮길 때는 옛 PC의 `backups\<이름>` 폴더를 새 데이터 루트의 `backups\` 아래에 복사한 뒤 같은 명령을 `-DataRoot`와 함께 실행합니다.

## 8. 데이터 루트 옮기기

비어 있는 새 로컬 폴더를 정한 뒤 실행합니다. 서비스를 멈추고 복사한 다음, 원본 해시와 파일 수를 확인하고 전환합니다. 지금 위치는 지우지 않습니다.

```powershell
scripts\start.ps1 -ChangeDataRoot E:\DropMyInfoData
```

확인이 끝나고 새 위치에서 잘 열리면 옛 폴더는 직접 지워도 됩니다.

## 9. 호스트 에이전트(선택)

PC의 CPU·메모리·디스크 실측값과 "기본 앱으로 열기"는 이 PC에서 도는 작은 에이전트가 맡습니다. 없어도 나머지 기능은 그대로 동작합니다.

1. 에이전트 실행 파일을 빌드합니다.

   ```powershell
   cd services\host-agent; uv run pyinstaller --onefile --noconsole --name dmi-host-agent dmi_agent.py; cd ..\..
   ```

2. 로그온할 때 자동으로 시작되도록 등록합니다(지금 사용자 권한, 관리자 권한 불필요).

   ```powershell
   scripts\start.ps1 -RegisterAgent
   ```

3. 등록을 지우려면 다음을 실행합니다.

   ```powershell
   scripts\start.ps1 -UnregisterAgent
   ```

서명하지 않은 실행 파일이라, 다른 PC에서 받아 처음 실행하면 SmartScreen이 경고할 수 있습니다. 직접 빌드한 파일이 맞는지 확인한 뒤 [추가 정보] → [실행]을 누릅니다. 에이전트는 127.0.0.1에서만 받고, 토큰이 있는 요청만 처리합니다.

## 10. ChatGPT 연결(선택)

AI 정리·질문 답변은 설정 → AI에서 **ChatGPT 연결**을 누르고 새 창에서 로그인해 연결합니다. 보내기 전에 어떤 자료가 나가는지 확인 창이 뜨고, 민감 자료는 기본적으로 막힙니다. 연결하지 않아도 키워드·의미 검색과 원본 열람은 됩니다.

## 11. 문제 해결

| 증상 | 확인 |
|---|---|
| "Docker Desktop이 실행 중이 아닙니다" | Docker Desktop을 켜고 고래 아이콘이 멈출 때까지 기다린 뒤 다시 실행 |
| 시작 검사가 OneDrive 때문에 멈춤 | 3장처럼 OneDrive 밖 로컬 폴더를 데이터 루트로 |
| "저장된 원본은 있는데 데이터베이스가 비어 있습니다" | 데이터 루트를 잘못 고른 경우가 많습니다. `-DataRoot`로 원래 폴더를 지정. 정말 DB만 잃었다면 7장 복원 |
| 화면 위에 "일부 처리 기능이 잠시 멈췄습니다" | 설정 → 시스템 상태에서 '응답 없음'인 서비스를 확인. 대개 몇 분 안에 스스로 다시 켜집니다. 계속되면 `scripts\start.ps1 -NoBuild` |
| 큰 폴더 색인이 멈춘 듯함 | 작업 상태 화면에서 단계 확인. 처리 중에 worker가 다시 켜지면 최대 약 6분 뒤 이어서 처리합니다 |
| 메모리 부족으로 컨테이너가 꺼짐 | 2장의 WSL2 메모리 10GB 확인 |

로그는 데이터 루트의 `logs\`에 있습니다(파일당 10MB × 5개, 30일 보관). 로그에는 자료 본문·검색어·토큰을 남기지 않습니다.
