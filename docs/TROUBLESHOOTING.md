# Troubleshooting

Start with the built-in check. It is read-only and covers most of what breaks on a new machine:

```bash
auto-pickle doctor
auto-pickle doctor --json     # for an issue report
```

---

<a id="naver"></a>
## 네이버: "이 환경에서는 로그인할 수 없어요"

네이버는 로그인 요청이 **평소 쓰던 환경**과 다르다고 판단하면 이 메시지를 띄웁니다.
전형적인 원인은 조합으로 나타납니다.

| 원인 | 흔한 상황 | 확인 방법 |
|---|---|---|
| 데이터센터 IP | 클라우드 VM, GitHub Actions, 사내 프록시 | `curl ifconfig.me` 결과가 집 IP와 다른가 |
| 새 브라우저 프로필 | 매 실행마다 새 `user_data_dir` | 쿠키 수가 0인가 |
| 헤드리스 흔적 | `headless=True`, GPU 없음 | `headless: false`로 바꿔도 같은가 |
| 시간대·언어 불일치 | 서버가 UTC, `en-US` | 페이지의 `Intl.DateTimeFormat().resolvedOptions().timeZone` |
| 자동화 탐지 | WebDriver 플래그, 빠른 입력 | 사람 손 로그인은 되는데 스크립트만 실패하는가 |

### 해결 순서

**1) 로컬 브릿지에서 실행하는지 확인합니다.** 요청이 클라우드에서 도는 순간 위 표의
첫 줄이 걸립니다. `auto-pickle`은 요청을 **당신의 PC**에서 실행해야 합니다.

**2) 프로필을 고정합니다.** `profile` 값을 지정하면 `.auto-pickle/browser-profile/<이름>`이
계속 재사용됩니다.

```json
{ "kind": "local_browser_task", "script": "naver_login_check.py", "profile": "naver" }
```

**3) 한 번은 손으로 로그인합니다.** 이게 핵심입니다. 자동화로 로그인 폼을 채우면
캡차·기기 인증이 걸릴 수 있습니다. 브라우저가 보이는 상태로 띄워서 직접 로그인하세요.

```bash
python examples/browser/naver_login_check.py --login --timeout 180
# 또는 잡으로:
auto-pickle submit --kind local_browser_task --title "naver login once" \
  --set script=naver_login_check.py --set profile=naver \
  --set 'args=["--login"]' --set headless=false
```

로그인 후에는 같은 프로필에 쿠키가 남아, 이후 자동 실행은 로그인된 상태로 시작합니다.
`naver_login_check.py`는 로그인 상태면 종료 코드 `0`, 아니면 `10`을 돌려줍니다.

**4) 브라우저 채널을 실제 브라우저로 맞춥니다.**

```json
{ "browser": { "channel": "chrome", "headless": false } }
```

`channel: "chromium"`은 Playwright가 내려받은 빌드라 지문이 다릅니다. 설치된 Chrome/Edge를
쓰려면 `chrome` 또는 `msedge`로 두세요.

**5) 요청 빈도를 낮춥니다.** 몇 초 간격의 반복 로그인 시도는 그 자체로 의심 신호입니다.
사람이 하는 정도의 간격을 두세요.

### 그래도 안 되면

- **2단계 인증**: 기기 등록이 필요할 수 있습니다. 손 로그인으로 기기를 한 번 등록하세요.
- **IP 자체가 차단**: 사무실 VPN·프록시를 쓰고 있다면 끄고 시도해 보세요.
- **프로필 손상**: `.auto-pickle/browser-profile/<이름>`을 백업 후 새 이름으로 다시 로그인.
- **Playwright Chromium 미설치**: `python -m playwright install chromium`.

> 약관을 확인하세요. 자동 로그인·수집이 금지된 서비스도 있습니다. 본인 계정, 본인 데이터에만 사용하세요.

---

<a id="claude"></a>
## `claude was not found on PATH`

```bash
npm i -g @anthropic-ai/claude-code
claude --version
```

찾았는데도 서비스에서만 실패한다면 **PATH 문제**입니다. launchd와 작업 스케줄러는 셸
프로필(`.zshrc`, `.bashrc`)을 읽지 않습니다.

```json
{ "exec": { "claudeBin": "/opt/homebrew/bin/claude" } }
```

- macOS: `which claude` 결과를 그대로 넣으세요.
- Windows: `claude.cmd`의 전체 경로. `where claude`로 확인합니다.
- Linux: `which claude`, 보통 `~/.local/bin/claude` 또는 npm 전역 경로.

---

<a id="git"></a>
## git 관련

| 메시지 | 의미 | 해결 |
|---|---|---|
| `another worker is running` | 락이 살아 있음 | `auto-pickle status`로 pid 확인, 해당 프로세스 종료 |
| `could not fast-forward` | 로컬과 원격이 갈라짐 | 수동으로 정리: `git pull --rebase` |
| `committed locally but push failed` | 인증/권한 | `gh auth status`, 원격 URL, 브랜치 보호 확인 |
| `no git identity` | `user.name`/`user.email` 없음 | `git config user.name "…"` 설정 (없으면 `auto-pickle@localhost`로 커밋) |
| `not-a-git-repo` | `--root`가 저장소가 아님 | `git init` 또는 올바른 `--root` |

`auto-pickle`은 **force push를 하지 않습니다.** 충돌은 항상 사람이 정리하도록 두고,
그동안 결과 파일은 디스크에 남아 있습니다.

---

<a id="playwright"></a>
## Playwright 관련

| 증상 | 원인 | 해결 |
|---|---|---|
| `Executable doesn't exist at …/chrome-linux/chrome` | 브라우저 미설치 | `python -m playwright install chromium` |
| `Target page, context or browser has been closed` | 프로필을 다른 프로세스가 점유 | 남은 Chrome 종료 후 재시도 |
| `ProcessSingleton` / `SingletonLock` | 같은 프로필 동시 사용 | 프로필 이름을 나누거나 워커를 하나만 |
| `channel "chrome" not found` | Chrome 미설치 | `msedge`로 바꾸거나 `playwright install chrome` |
| 스크립트가 30초 만에 죽음 | 기본 타임아웃 | 잡에 `timeoutSeconds`를 크게 |

프로필은 git에서 제외됩니다(`.auto-pickle/`). 백업하려면 폴더를 복사하세요 — 로그인 세션이
들어 있으니 암호화된 곳에 두는 것이 좋습니다.

---

<a id="service"></a>
## 백그라운드 서비스

**macOS (launchd)**

```bash
launchctl print gui/$(id -u)/com.auto-pickle.worker | head -30
tail -f logs/worker.log
launchctl kickstart -k gui/$(id -u)/com.auto-pickle.worker   # 재시작
./scripts/install-launchd.sh "$PWD" --uninstall
```

`ProgramArguments`의 파이썬 경로가 절대 경로인지, `WorkingDirectory`가 저장소인지 확인하세요.

**Linux (systemd)**

```bash
systemctl --user status auto-pickle
journalctl --user -u auto-pickle -f
systemctl --user restart auto-pickle
```

로그아웃 후에도 돌리려면 `sudo loginctl enable-linger $USER`.

**Windows (작업 스케줄러)**

```powershell
schtasks /Query /TN auto-pickle /V /FO LIST
schtasks /Run /TN auto-pickle
.\scripts\install-scheduled-task.ps1 -Uninstall
```

`pythonw.exe`로 실행하므로 콘솔 창이 뜨지 않습니다. 결과는 `dispatch/done`과 `logs/`에서 확인하세요.

---

<a id="windows"></a>
## Windows 특유의 것들

- **`.sh` 배포 스크립트**는 Git for Windows의 `bash`가 PATH에 있어야 합니다. 없으면
  `.ps1`로 바꾸는 편이 낫습니다. 에러 메시지에 그대로 안내가 나옵니다.
- **경로 길이**: 260자를 넘는 경로는 `\\?\` 접두사가 필요할 수 있습니다. 저장소를 짧은
  경로(`C:\bridge`)에 두는 것을 권장합니다.
- **인코딩**: 콘솔이 cp949여도 결과는 UTF-8로 저장됩니다(`errors="replace"`).
- **Defender/백신**: 실행 파일이 처음 실행될 때 지연되거나 차단될 수 있습니다. `.venv`를 예외 처리하세요.
- **줄바꿈**: 결과 JSON은 LF로 씁니다. `core.autocrlf`가 켜져 있어도 diff가 생기지 않도록
  `.gitattributes`에서 `*.json text eol=lf`를 지정해 두었습니다.

---

<a id="perf"></a>
## 느리거나 계속 실패할 때

```bash
auto-pickle status           # 대기/완료/보관, 락, 마지막 결과
auto-pickle list --limit 20  # 최근 결과와 요약
auto-pickle run --once --json
```

- `queue.maxPerTick`가 작으면 밀린 작업이 천천히 처리됩니다.
- 작업 하나가 오래 걸리면 `timeoutSeconds`와 `worker.pollSeconds`를 함께 보세요. 틱은
  순차 실행이므로 긴 작업은 뒤 작업을 기다리게 합니다.
- 로그: `logs/auto-pickle.log`(JSON lines, 비밀 마스킹됨).

문제를 보고할 때는 `auto-pickle doctor --json`과 해당 잡의 `dispatch/done/<id>.json`
(`stdoutTail`/`stderrTail`만)을 함께 올려 주세요. **웹훅 URL과 프로필 폴더는 절대 올리지 마세요.**
