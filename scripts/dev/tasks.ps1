# InsightQL 本地工作流（Windows 无 make 时的等价入口）
# 用法：pwsh scripts/dev/tasks.ps1 up|down|down-clean|logs|seed|migrate|migrate-uniauth|dw-up|dw-data|token|verify
param(
    [Parameter(Position = 0)]
    [ValidateSet("up", "down", "down-clean", "logs", "seed", "migrate", "migrate-uniauth",
        "dw-up", "dw-data", "token", "verify", "recall-rebuild", "recall-eval",
        "dev-reset")]
    [string]$Task = "help",
    [string]$Args = ""
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

function Invoke-Maven([string[]]$MavenArgs) {
    if (-not $env:JAVA_HOME -or -not (Test-Path (Join-Path $env:JAVA_HOME "bin\java.exe"))) {
        $candidate = Join-Path $env:USERPROFILE ".jdks\jdk21"
        if (Test-Path (Join-Path $candidate "bin\java.exe")) {
            $env:JAVA_HOME = $candidate
        }
        else {
            throw "需要 JDK 21：请设置 JAVA_HOME（当前为空或不是 JDK 目录）"
        }
    }
    $env:Path = "$env:JAVA_HOME\bin;$env:Path"
    Push-Location (Join-Path $Root "backend\uniauth")
    try {
        # PowerShell 直接调 .cmd 会按 =/ 拆参，必须整串交给 cmd。
        cmd /c "mvnw.cmd -B $($MavenArgs -join ' ') 2>&1"
        if ($LASTEXITCODE -ne 0) { throw "mvn 失败：$($MavenArgs -join ' ')" }
    }
    finally { Pop-Location }
}

switch ($Task) {
    "up" { docker compose up -d --pull never --wait }
    "down" { docker compose down }
    "down-clean" { docker compose down -v }
    "logs" { docker compose logs -f --tail=100 }
    "seed" {
        Get-Content "infra\db\uniauth\seed.sql" -Raw -Encoding utf8 |
            docker compose exec -T pg-uniauth psql -U uniauth_owner -d uniauth -v ON_ERROR_STOP=1 -f -
    }
    "migrate" {
        Push-Location "backend\insightql"
        try { uv run --python 3.12 alembic upgrade head } finally { Pop-Location }
    }
    "migrate-uniauth" { Invoke-Maven @("-q", "flyway:migrate") }
    "dw-up" { docker compose up -d --wait mysql-dw }
    "dw-data" {
        # $Args 是脚本参数（--orders 20000 --days 60 这种），整串交给 uv
        $dwArgs = @()
        if ($Args) { $dwArgs = $Args -split '\s+' | Where-Object { $_ } }
        uv run --python 3.12 --no-project --with pymysql scripts/gen_dw_data.py @dwArgs
    }
    "token" { bash scripts/dev/oidc-token.sh $Args }
    "recall-rebuild" {
        Push-Location "backend\insightql"
        try { .\.venv\Scripts\python.exe ..\..\scripts\dev\w6-recall-rebuild.py } finally { Pop-Location }
    }
    "recall-eval" {
        Push-Location "backend\insightql"
        try { .\.venv\Scripts\python.exe ..\..\scripts\dev\w6-recall-eval.py } finally { Pop-Location }
    }
    "dev-reset" {
        # 验收用整库重放：删卷重建 → 迁移 → 认证种子 → 数仓数据。
        # 语义层不在这里灌：重启 insightql 时 ensure_semantic_seed 只写 MDL v1，
        # 因此不会带入回滚版本、冒烟组织或历史审计。
        Write-Host "[1/5] 删除卷并重建依赖"
        docker compose down -v --remove-orphans
        docker compose up -d --pull never --wait
        Write-Host "[2/5] 平台库迁移到 head"
        Push-Location "backend\insightql"
        try { uv run --python 3.12 alembic upgrade head } finally { Pop-Location }
        Write-Host "[3/5] 认证库 Flyway 迁移"
        Invoke-Maven @("-q", "flyway:migrate")
        Write-Host "[4/5] 重放认证种子"
        Get-Content "infra\db\uniauth\seed.sql" -Raw -Encoding utf8 |
            docker compose exec -T pg-uniauth psql -U uniauth_owner -d uniauth -v ON_ERROR_STOP=1 -f -
        Write-Host "[5/5] 重放数仓数据"
        uv run --python 3.12 --no-project --with pymysql scripts/gen_dw_data.py
        Write-Host "dev-reset 完成：重启 insightql 后自动写入 6 模板 v1、2 模型、MDL v1"
    }
    "verify" {
        Push-Location "backend\insightql"
        try {
            uv run --python 3.12 ruff check .
            uv run --python 3.12 mypy app
            uv run --python 3.12 pytest -q -p no:warnings
        }
        finally { Pop-Location }
        uv run --python 3.12 --no-project scripts/check_ddl_comments.py
        uv run --python 3.12 --no-project scripts/check_permission_codes.py
        Invoke-Maven @("verify")
        Push-Location "frontend"
        try { corepack pnpm lint; corepack pnpm typecheck; corepack pnpm test }
        finally { Pop-Location }
        "ALL LOCAL CHECKS PASSED"
    }
    default {
        "用法：pwsh scripts/dev/tasks.ps1 up|down|down-clean|logs|seed|migrate|migrate-uniauth|dw-up|dw-data|token|verify"
    }
}
