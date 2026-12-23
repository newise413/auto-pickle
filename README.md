<p align="center">
  <img src="assets/hero.jpg" alt="auto-pickle — a bridge from your repository to your own machine" width="100%" />
</p>

<h1 align="center">auto-pickle</h1>

<p align="center"><strong>깃허브에 작업을 올리면, 내 컴퓨터가 대신 실행합니다.</strong><br />
A cross-platform bridge that runs queued jobs on your own machine — your IP, your browser, your CLI.</p>

<p align="center">
  <a href="README.md">한국어</a> ·
  <a href="docs/en/README.md">English</a> ·
  <a href="docs/ARCHITECTURE.md">아키텍처</a> ·
  <a href="docs/TROUBLESHOOTING.md">트러블슈팅</a>
</p>

<p align="center">
  <a href="https://github.com/newise413/auto-pickle/actions/workflows/ci.yml"><img src="https://github.com/newise413/auto-pickle/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license" /></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-4EAA25" alt="macOS, Windows, Linux" />
  <img src="https://img.shields.io/badge/tests-134%20passing-brightgreen" alt="134 tests" />
</p>

---

## 이게 뭔가요?

클라우드에서 브라우저를 돌리면 네이버·은행·사내 시스템이 **"이 환경에서는 로그인할 수 없어요"** 로 막습니다.
데이터센터 IP에, 처음 보는 빈 브라우저에, UTC 시간대에, GPU도 폰트도 없는 헤드리스 브라우저니까요.

`auto-pickle`은 반대로 갑니다. **명령은 깃허브로, 실행은 내 PC에서.**

```
휴대폰/웹/다른 에이전트 ──(job.json 커밋)──▶ GitHub 저장소 ──(pull)──▶ 내 컴퓨터의 워커
                                                                          │
                                          ┌───────────────────────────────┤
                                          │  claude CLI · 내 크롬 프로필 · 배포 스크립트 · 허용된 명령
                                          └───────────────────────────────┤
                                                                          ▼
                    결과 확인 ◀──(done.json 커밋·푸시)── 내 컴퓨터의 워커 ──(선택) 웹훅 알림
```

- **의존성 0개.** 파이썬 표준 라이브러리만으로 동작합니다. (브라우저 작업을 쓸 때만 Playwright)
- **셸을 쓰지 않습니다.** 모든 실행은 `shell=False` + argv 리스트. `&&`, `|`, `$()`가 끼어들 수 없습니다.
- **macOS / Windows / Linux 동일한 코드.** `pathlib`, `shutil.which`, `sys.executable`, UTF-8 고정.
- **큐가 곧 감사 로그.** 무엇을 언제 요청했고 무엇이 나왔는지 git 히스토리에 그대로 남습니다.

> **⚠️ 먼저 읽어 주세요.** 큐에 들어간 작업은 **내 컴퓨터에서 내 권한으로 실행**됩니다.
> 큐 저장소는 반드시 **비공개(Private)** 로 두고, 접근 권한을 아는 사람만 초대하세요. [보안 체크리스트](#security)를 꼭 확인하세요.

---

## 목차

| | |
|---|---|
| [왜 원격 브라우저는 막히고, 로컬 브릿지는 뚫릴까?](#why) | [30초 요약](#why) |
| [설치](#install) | [macOS · Linux · Windows](#install) |
| [5분 안에 첫 작업 실행하기](#quickstart) | [큐 저장소 → 워커 → 결과](#quickstart) |
| [지원하는 작업](#kinds) | `claude_task` · `local_browser_task` · `deploy_task` · `shell_task` |
| [동작 원리](#how) | 파일 프로토콜, 상태, 실패 처리 |
| [CLI 레퍼런스](#cli) | `init` `doctor` `run` `submit` `list` `status` |
| [설정 레퍼런스](#config) | `config.json` 전체 키 |
| [백그라운드 서비스로 등록](#service) | launchd · systemd · 작업 스케줄러 |
| [알림(웹훅)](#notify) | Slack · Discord · ntfy |
| [보안 체크리스트](#security) | 큐 저장소를 다루는 규칙 |
| [트러블슈팅](#troubleshooting) | 네이버 차단, `claude` 없음, git identity |
| [자주 묻는 질문](#faq) | |
| [기여하기](#contributing) | |

---

<a id="why"></a>
## 왜 원격 브라우저는 막히고, 로컬 브릿지는 뚫릴까?

사이트가 "비정상 환경"을 판단할 때 보는 신호는 대개 이 네 가지입니다.

| 판단 신호 | 클라우드/서버의 브라우저 | 내 PC의 브라우저 (`auto-pickle`) |
|---|---|---|
| **IP** | AWS·GCP·IDC 대역, 해외 위치 | 집·사무실 회선, 평소 쓰던 그 IP |
| **쿠키·세션** | 매번 새 프로필 → 로그인 이력 없음 | 한 번 손으로 로그인하면 프로필에 계속 남음 |
| **브라우저 지문** | 헤드리스, WebGL/GPU 없음, 폰트 목록 빈약 | 실제 Chrome/Edge, 실제 GPU·폰트·확장 |
| **로캘·시간대** | UTC, `en-US` | 시스템 그대로 (`Asia/Seoul`, `ko-KR`) |

`auto-pickle`은 이 신호들을 **위조하지 않습니다.** 그냥 **원래 그 사람이 쓰던 환경에서 실행**합니다.
그래서 "우회"가 아니라 "원래 자리로 돌려놓는" 쪽에 가깝습니다.

한 번만 손으로 로그인해 두면, 그 뒤로는 자동화가 같은 프로필을 재사용합니다.
→ [네이버 로그인 예제](examples/browser/naver_login_check.py) · [트러블슈팅: "이 환경에서는 로그인할 수 없어요"](docs/TROUBLESHOOTING.md#naver)

> 사이트 약관은 각자 확인하세요. 본인 계정에만, 사람이 직접 하는 정도의 빈도로 쓰는 것을 권장합니다.

---

<a id="install"></a>
## 설치

**요구 사항:** Python 3.10+ · git · (선택) Claude Code CLI · (선택) Playwright

<details open>
<summary><strong>macOS / Linux</strong></summary>

```bash
git clone https://github.com/newise413/auto-pickle.git
cd auto-pickle

./scripts/install.sh --browser     # .venv 생성 + 설치 + 큐 초기화 (+ Playwright Chromium)
source .venv/bin/activate          # 선택: auto-pickle 을 PATH에 올리기
auto-pickle doctor                 # 이 컴퓨터에서 뭐가 되는지 확인
```

서비스로 등록하려면:

```bash
./scripts/install.sh --service launchd    # macOS
./scripts/install.sh --service systemd    # Linux
```

`install.sh`는 **다시 실행해도 안전**합니다. 이미 있는 `.venv`, `config.json`, 큐는 건드리지 않습니다.
무엇이 실행될지 먼저 보고 싶으면 `./scripts/install.sh --dry-run`.

</details>

<details open>
<summary><strong>Windows (PowerShell)</strong></summary>

```powershell
git clone https://github.com/newise413/auto-pickle.git
cd auto-pickle

.\scripts\install.ps1 -Browser     # .venv 생성 + 설치 + 큐 초기화 (+ Playwright Chromium)
.\.venv\Scripts\auto-pickle.exe doctor
```

작업 스케줄러에 등록하려면:

```powershell
.\scripts\install.ps1 -Service
# 또는
.\scripts\install-scheduled-task.ps1 -Root $PWD -IntervalMinutes 5
```

Windows에서는 `claude`, `npm`, `gh`가 `.cmd` 셔틀입니다. `auto-pickle`은 `PATHEXT`를 따라
`claude.cmd`까지 찾아가므로, `exec.claudeBin`에 경로를 직접 넣을 일은 거의 없습니다.

</details>

<details>
<summary><strong>수동 설치 (venv를 직접 관리하고 싶을 때)</strong></summary>

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[browser]"          # 브라우저 작업이 필요 없으면 -e . 만
python -m playwright install chromium
auto-pickle init
```

</details>

---

<a id="quickstart"></a>
## 5분 안에 첫 작업 실행하기

### 1) 큐 저장소를 내 것으로 만들기 (비공개)

`auto-pickle`은 **아무 깃 저장소나 큐로 씁니다.** 이 공개 저장소를 그대로 쓰지 말고, 내 저장소를 하나 만드세요.

```bash
gh repo create my-bridge --private --clone   # 또는 GitHub에서 New repository → Private
cd my-bridge
auto-pickle init                             # dispatch/{pending,done,archive}, config.json, .gitignore 생성
git add . && git commit -m "init queue" && git push -u origin main
```

### 2) 워커 켜기 (내 PC에서)

```bash
auto-pickle --root /path/to/my-bridge run
# 2026-12-05T09:00:00+09:00 · nothing to do · pull: pulled · commit: skipped
```

### 3) 다른 기기에서 작업 올리기

휴대폰 GitHub 앱이나 웹에서 파일 하나만 추가하면 됩니다.
`dispatch/pending/20261205-0900-hello.json`:

```json
{
  "kind": "claude_task",
  "title": "hello",
  "repo": "my-site",
  "prompt": "README 마지막에 오늘 날짜로 한 줄 추가하고 커밋해줘"
}
```

또는 CLI로:

```bash
auto-pickle submit --kind shell_task --title "test suite" \
  --set 'argv=["npm","test"]' --set 'cwd="my-site"' --push
```

### 4) 결과 확인

워커가 1분 안에 가져가 실행하고, `dispatch/done/20261205-0900-hello.json`을 커밋·푸시합니다.

```json
{
  "id": "20261205-0900-hello",
  "kind": "claude_task",
  "ok": true,
  "summary": "claude finished in my-site",
  "durationMs": 42117,
  "exitCode": 0,
  "stdoutTail": "…",
  "bridge": { "version": "0.1.0", "platform": "Darwin", "python": "3.12.4" }
}
```

```bash
auto-pickle list          # 최근 결과
auto-pickle status        # 대기/완료/보관 개수, 락, 마지막 결과
```

---

<a id="kinds"></a>
## 지원하는 작업

| kind | 하는 일 | 대표 용도 |
|---|---|---|
| `claude_task` | 이 PC의 `claude` CLI를 `-p <prompt>`로 실행 | 코드 수정, 문서 갱신, 리팩터링 |
| `local_browser_task` | 내 브라우저 프로필로 Playwright 스크립트 실행 **또는** URL 열기 | 네이버 로그인 확인, 사내 시스템, 스크린샷 |
| `deploy_task` | 저장소를 `git pull --ff-only` 한 뒤 배포 스크립트 실행 | 정적 사이트·Vercel·사내 배포 |
| `shell_task` | **허용 목록에 있는** 명령만 argv로 실행 | 빌드, 테스트, 린트 |
| `playwright_script`, `browser_task` | `local_browser_task`의 별칭 | |

### 공통 필드

| 필드 | 타입 | 설명 |
|---|---|---|
| `kind` | string | **필수.** 위 표의 값 |
| `title` | string | 결과·알림에 표시할 이름 (없으면 파일명) |
| `timeoutSeconds` | number | 이 작업만의 제한 시간 (최대 86400) |
| `cwd` / `repo` | string | 작업 디렉터리. `repos` 맵의 키나 상대 경로 |
| `args` | string[] | 스크립트/CLI에 덧붙일 인자 |

### `local_browser_task`

```json
{
  "kind": "local_browser_task",
  "title": "네이버 세션 확인",
  "script": "naver_login_check.py",
  "profile": "naver",
  "headless": false,
  "args": ["--login", "--timeout", "180"]
}
```

- `script`는 `browser.scriptDir`(기본 `scripts/browser`) 기준으로 찾습니다.
- 스크립트에는 환경변수로 프로필 경로가 전달됩니다:
  `AUTO_PICKLE_PROFILE_DIR`, `AUTO_PICKLE_HEADLESS`, `AUTO_PICKLE_CHANNEL`, `AUTO_PICKLE_JOB_ID`.
- `script` 대신 `url`만 주면 **평소 쓰는 기본 브라우저로 그 페이지만** 엽니다 (자동화 없음).

### `claude_task`

```json
{
  "kind": "claude_task",
  "title": "야간 문서 정리",
  "repo": "my-site",
  "prompt": "지난 20개 커밋을 읽고 CHANGELOG.md를 갱신해줘",
  "timeoutSeconds": 1800
}
```

실행되는 명령은 `exec.claudeArgs` 템플릿으로 정해집니다(기본 `-p {prompt} --permission-mode acceptEdits`).

<a id="claude-login"></a>
### 클로드 로그인이 풀리지 않게 하기 (`auto-pickle login`)

`claude_task`는 이 컴퓨터의 명령줄 `claude`를 부릅니다. 클로드 데스크톱 앱에 로그인돼 있어도 명령줄은 따로 로그인해야 하고, `claude auth login`으로 한 대화형 로그인은 기간이 지나면 풀립니다. 그러면 사람이 없는 워커는 모든 `claude_task`를 `Failed to authenticate`로 실패합니다.

사람 없이 도는 작업에는 기간이 긴 토큰을 씁니다. 워커를 둔 컴퓨터에서 한 번만 하면 됩니다.

```bash
auto-pickle --root <큐 저장소 폴더> login
```

1. `claude setup-token`이 실행돼 브라우저가 열립니다. 클로드 계정으로 승인하면 토큰이 한 줄 나옵니다.
2. 그 토큰을 복사해 `토큰:` 물음에 붙여 넣습니다. 화면에는 보이지 않습니다.
3. 저장한 토큰으로 `claude`를 한 번 불러 확인합니다.

토큰은 큐 저장소의 `.auto-pickle/claude-token`에만 저장됩니다(`auto-pickle init`이 `.auto-pickle/`을 `.gitignore`에 넣습니다). config.json, 작업 파일, 로그, 결과 파일에는 들어가지 않습니다. 환경변수 `CLAUDE_CODE_OAUTH_TOKEN`이 이미 있으면 그 값을 씁니다. 지우려면 `auto-pickle login --forget`. 토큰을 채팅창이나 저장소에 붙여 넣지 마세요.

### `deploy_task`

```json
{
  "kind": "deploy_task",
  "repo": "my-site",
  "script": "scripts/deploy.sh",
  "pull": true
}
```

`.sh`는 bash, `.ps1`은 PowerShell, `.py`는 워커의 파이썬, `.cmd/.bat`은 `cmd /c`로 실행됩니다.
**fast-forward가 안 되면 배포하지 않고 실패**합니다. 검토하지 않은 머지를 배포 직전에 만들지 않기 위해서입니다.

### `shell_task`

```json
{ "kind": "shell_task", "argv": ["npm", "run", "build"], "cwd": "my-site" }
```

`exec.shellAllowlist`에 있는 실행 파일만 시작할 수 있습니다. 문자열 `command`도 받지만
셸 메타문자(`| & ; > < $( )` 등)가 있으면 **거부**합니다. `argv` 사용을 권장합니다.

---

<a id="how"></a>
## 동작 원리

```mermaid
flowchart LR
  subgraph R["GitHub 저장소 (비공개)"]
    P["dispatch/pending/*.json"]
    D["dispatch/done/*.json"]
    A["dispatch/archive/*.json"]
  end

  subgraph M["내 컴퓨터"]
    W["worker<br/>poll · lock · scan"]
    H["handler<br/>claude / browser / deploy / shell"]
    G["git"]
    X["로컬 환경<br/>IP · 브라우저 프로필 · CLI"]
  end

  W -- "1. git pull --ff-only" --> P
  W -- "2. 작업 선택" --> H
  H --> X
  H -- "3. 결과" --> D
  P -. "처리한 요청 보관" .-> A
  D -- "4. commit · pull --rebase · push" --> G
  G --> R
  D -. "5. 선택: 웹훅" .-> N["Slack / Discord / ntfy"]
```

### 한 틱(tick)의 순서

1. **pull** — 실패해도 이미 받아 둔 작업은 실행합니다(오프라인 노트북).
2. **scan** — `dispatch/pending/*.json`을 파일명 순으로 읽습니다. `done`에 결과가 있는 파일은 건너뜁니다.
3. **execute** — 핸들러가 로컬에서 실행합니다. 셸 없이, 허용된 경로 안에서.
4. **write** — `dispatch/done/<id>.json`을 임시 파일 + `os.replace`로 **원자적**으로 씁니다.
5. **archive** — 처리한 요청은 `dispatch/archive/`로 옮겨 감사 기록으로 남깁니다.
6. **commit / push** — `done`·`archive` 변경분을 한 커밋으로 올립니다. 푸시 실패는 작업 실패가 아닙니다.
7. **notify** — 설정했다면 한 줄 요약을 웹훅으로 보냅니다. 실패는 로그만 남깁니다.

### 실패는 어떻게 보이나

| 상황 | 결과 |
|---|---|
| 명령이 0이 아닌 코드로 종료 | `ok: false`, `exitCode`, `stderrTail` |
| 시간 초과 | `ok: false`, `exitCode: 124`, `summary: "timed out after …"` |
| 실행 파일이 없음 | `ok: false`, `exitCode: 127` |
| JSON이 깨졌거나 `kind`가 없음 | `ok: false`, `meta.rejected: true` + **파일은 archive로 이동**(무한 재시도 방지) |
| 푸시 실패 | 결과 파일은 이미 디스크에 있음. 다음 틱에 다시 시도 |

작업자 자체가 죽는 경우는 없도록, 핸들러의 모든 예외를 잡아 결과로 바꿉니다.

---

<a id="cli"></a>
## CLI 레퍼런스

```text
auto-pickle [--root DIR] [--config FILE] [--log-level LEVEL] <command>
```

| 명령 | 설명 |
|---|---|
| `init` | `dispatch/{pending,done,archive}` + `config.json` + `.gitignore` 생성 |
| `doctor` | 파이썬·git·identity·큐 권한·claude·playwright·락 상태 점검 (`--json`) |
| `run` | 워커 실행. `--once`, `--max-ticks N`, `--interval 초` |
| `submit` | 작업을 `pending`에 기록. `--file`, `--json`, `--kind`, `--set k=v`, `--push` |
| `list` | 최근 결과 (`--limit`, `--json`) |
| `status` | 대기/완료/보관 개수, 락 보유자, 마지막 결과 |
| `config` | 적용된 설정 전체를 JSON으로 출력 |

**종료 코드:** `0` 성공 · `1` 실패한 작업 있음 · `2` 사용법 오류 또는 락 점유 중

**환경변수:** `AUTO_PICKLE_REPO_DIR` `AUTO_PICKLE_CONFIG` `AUTO_PICKLE_BRANCH`
`AUTO_PICKLE_POLL_SECONDS` `AUTO_PICKLE_CLAUDE_BIN` `AUTO_PICKLE_WEBHOOK_URL`

---

<a id="config"></a>
## 설정 레퍼런스

`auto-pickle init`이 만드는 `config.json`(기본값은 [config.example.json](config.example.json)과 동일).
경로는 저장소 루트 기준 상대 경로입니다.

| 키 | 기본값 | 설명 |
|---|---|---|
| `repo.autoPull` | `true` | 틱마다 `git pull --ff-only` |
| `repo.commitResults` | `true` | 결과를 커밋 |
| `repo.pushResults` | `true` | 커밋을 푸시 |
| `repo.branch` / `repo.remote` | `main` / `origin` | |
| `queue.pendingDir` | `dispatch/pending` | 요청 |
| `queue.doneDir` | `dispatch/done` | 결과 |
| `queue.archiveDir` | `dispatch/archive` | 처리된 요청 |
| `queue.maxPerTick` | `5` | 한 번에 처리할 최대 개수 |
| `queue.maxJobBytes` | `262144` | 작업 파일 크기 상한(256 KiB) |
| `worker.pollSeconds` | `60` | 폴링 주기 |
| `worker.lockStaleSeconds` | `3600` | 이 시간이 지난 락은 인수 |
| `exec.defaultTimeoutSeconds` | `600` | 기본 제한 시간 |
| `exec.claudeBin` | `claude` | CLI 경로/이름 (`which`로 해석) |
| `exec.claudeArgs` | `["-p","{prompt}","--permission-mode","acceptEdits"]` | `{prompt}` 치환 |
| `exec.shellAllowlist` | `make,npm,pnpm,yarn,python,python3,pytest,node` | `shell_task` 허용 목록 |
| `exec.hideWindowOnWindows` | `true` | 콘솔 창 숨김(`CREATE_NO_WINDOW`) |
| `browser.scriptDir` | `scripts/browser` | 스크립트 탐색 경로 |
| `browser.profileDir` | `.auto-pickle/browser-profile` | 프로필 루트 (git 제외) |
| `browser.channel` | `chrome` | `chrome` / `msedge` / `chromium` |
| `notify.enabled` | `false` | 웹훅 사용 |
| `notify.webhookUrl` | `env:AUTO_PICKLE_WEBHOOK_URL` | `env:NAME` 참조 가능 |
| `notify.on` | `["done","failed"]` | 알림 이벤트 |
| `paths.allowedRoots` | `["."]` | 이 밖의 경로는 **거부** |
| `paths.searchRoots` | `[]` | `repo` 이름을 찾을 상위 경로 |
| `repos` | `{}` | `{"my-site": "/Users/me/my-site"}` 이름 → 경로 |

---

<a id="service"></a>
## 백그라운드 서비스로 등록

| OS | 방법 | 명령 |
|---|---|---|
| macOS | launchd 에이전트 | `./scripts/install-launchd.sh "$PWD"` |
| Linux | systemd 사용자 서비스 | `./scripts/install-systemd.sh "$PWD"` |
| Windows | 작업 스케줄러 (N분마다 `run --once`) | `.\scripts\install-scheduled-task.ps1 -Root $PWD` |

템플릿은 [templates/](templates)에 있고, 설치 스크립트가 절대 경로로 채워 넣습니다.

- macOS: `~/Library/LaunchAgents/com.auto-pickle.worker.plist` · 로그 `logs/worker.log`
- Linux: `~/.config/systemd/user/auto-pickle.service` · 로그 `journalctl --user -u auto-pickle`
- 로그아웃 상태에서도 돌리려면: `sudo loginctl enable-linger $USER`
- launchd·작업 스케줄러는 셸 프로필을 읽지 않습니다. `claude`가 안 잡히면 `exec.claudeBin`에 **절대 경로**를 넣으세요.

---

<a id="notify"></a>
## 알림(웹훅)

```bash
echo 'AUTO_PICKLE_WEBHOOK_URL=https://hooks.slack.com/services/...' >> .env
```

```json
{ "notify": { "enabled": true, "webhookUrl": "env:AUTO_PICKLE_WEBHOOK_URL" } }
```

Slack(`text`), Discord(`content`), ntfy·Mattermost·직접 만든 엔드포인트(`text`+`content`)를 자동으로 구분합니다.
웹훅 URL은 `.env`(git 제외)에만 두고, 로그에서는 마스킹됩니다.

---

<a id="security"></a>
## 보안 체크리스트

큐 파일은 **원격 명령**입니다. 이 저장소의 README에서 가장 중요한 부분입니다.

- [ ] **큐 저장소는 Private.** 공개 저장소에 `dispatch/pending`을 두면 누구나 당신의 PC에서 코드를 돌릴 수 있습니다.
- [ ] **브랜치 보호 + 리뷰.** 가능하면 `pending`에 직접 푸시하지 말고 PR로 넣으세요.
- [ ] **`shell_task` 허용 목록을 좁게.** 기본값에 `curl`, `bash`, `powershell`은 없습니다. 넣지 마세요.
- [ ] **`paths.allowedRoots`를 좁게.** 기본값은 저장소 루트 하나입니다. `~`나 `/`를 넣지 마세요.
- [ ] **`claude` 권한 모드 확인.** `acceptEdits`는 파일 수정을 자동 승인합니다. 저장소 경계를 신뢰할 수 있을 때만.
- [ ] **토큰은 `.env`에.** `config.json`에 비밀번호·토큰을 직접 쓰지 말고 `env:NAME` 참조를 쓰세요.
- [ ] **로그 마스킹은 안전망일 뿐.** `ghp_`, `sk-`, `xoxb-`, `AKIA`, `Bearer`, `password=` 형태를 가리지만, 비밀을 일부러 출력하지 마세요.
- [ ] **공용 PC에서는 워커를 돌리지 마세요.** 프로필에 로그인 세션이 그대로 들어 있습니다.
- [ ] **웹훅 URL은 비밀.** 유출되면 누구나 알림을 보낼 수 있습니다. 의심되면 재발급하세요.

설계상의 방어:

| 위협 | 방어 |
|---|---|
| 셸 인젝션 | `shell=False` + argv 리스트, 메타문자 거부 |
| 경로 탈출 | 모든 경로를 `resolve()` 후 `paths.allowedRoots`와 비교 |
| 임의 실행 | `shell_task` 허용 목록, `kind` 화이트리스트 |
| 무한 재시도 | 깨진 작업도 결과를 남기고 archive로 이동 |
| 중복 실행 | pid 락 + 원자적 결과 쓰기 + `done` 존재 시 건너뜀 |
| 비밀 유출 | UTF-8 테일만 저장 + 토큰 패턴 마스킹 |

자세한 내용은 [SECURITY.md](SECURITY.md).

---

<a id="troubleshooting"></a>
## 트러블슈팅

가장 흔한 것만:

| 증상 | 원인 / 해결 |
|---|---|
| 네이버 "이 환경에서는 로그인할 수 없어요" | [전용 문서](docs/TROUBLESHOOTING.md#naver) — 프로필로 한 번 손 로그인 후 재사용 |
| `Failed to authenticate` · 결과에 "클로드 로그인이 풀려" | 대화형 로그인은 기간이 지나면 풀립니다. 워커를 둔 컴퓨터의 터미널에서 `auto-pickle login`을 한 번 실행하세요([아래](#claude-login)). `auto-pickle doctor`의 `claude-login` 줄로 확인합니다 |
| `claude was not found on PATH` | `npm i -g @anthropic-ai/claude-code`, 또는 `exec.claudeBin`에 절대 경로 (Windows는 `claude.cmd`) |
| `git identity가 없다` | `git config user.name/email` 설정. 없으면 `auto-pickle@localhost`로 커밋 |
| `another worker is running` | 이미 워커가 돕니다. `auto-pickle status`로 pid 확인 후 종료 |
| `브라우저 프로필이 잠겨 있다` | 이전 Chromium이 남아 있음. 프로세스 종료 후 재시도 |
| launchd에서만 실패 | launchd는 셸 PATH를 모릅니다. plist의 `PATH` 또는 `exec.claudeBin` 확인 |
| Windows에서 `.sh` 배포 스크립트 | Git for Windows의 bash가 필요합니다. `.ps1`을 권장 |

전체 목록: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)

---

<a id="faq"></a>
## 자주 묻는 질문

**Q. 서버가 없어도 되나요?**
깃허브 저장소 하나면 됩니다. 워커는 내 PC에서 돕니다.

**Q. PC가 꺼져 있으면?**
작업은 큐에 그대로 남습니다. 켜는 순간 밀린 작업부터 처리합니다(`queue.maxPerTick`만큼).

**Q. 여러 대의 PC에서 같은 큐를 쓸 수 있나요?**
가능하지만 권장하지 않습니다. 두 대가 같은 `done` 파일을 쓰면 나중 것이 이깁니다.
한 대를 기본 워커로 두고, 다른 한 대는 `queue.pendingDir`를 분리하세요.

**Q. 휴대폰에서 실행할 수 있나요?**
휴대폰은 **요청만** 합니다(깃허브 웹/앱에서 JSON 추가). 실행은 항상 로컬 PC입니다.

**Q. 클라우드에서 도는 GitHub Actions와 뭐가 다른가요?**
Actions도 데이터센터 IP입니다. 은행·네이버·사내망은 여전히 막습니다.
`auto-pickle`은 **당신의 회선과 브라우저**를 씁니다.

**Q. 파이썬 말고 다른 언어로 큐를 쓸 수 있나요?**
큐는 그냥 JSON 파일입니다. 어떤 언어·도구든 파일을 쓰고 커밋하면 됩니다.

---

<a id="contributing"></a>
## 기여하기

이슈와 PR 환영합니다. 시작 전에 [CONTRIBUTING.md](CONTRIBUTING.md)를 읽어 주세요.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q            # 134 tests, OS 무관
ruff check . && ruff format --check .
```

새 작업 종류를 추가하려면:

1. `auto_pickle/handlers/`에 `handle(job, ctx)` 함수를 만들고
2. `handlers/__init__.py`의 `REGISTRY`에 등록하고
3. `tests/`에 성공·실패·검증 케이스를 추가하고
4. README의 표와 `examples/`에 예제를 추가하세요.

---

## 라이선스

[MIT](LICENSE) · © 2026 auto-pickle contributors

<p align="center"><sub>당신의 컴퓨터는, 당신 편입니다.</sub></p>
