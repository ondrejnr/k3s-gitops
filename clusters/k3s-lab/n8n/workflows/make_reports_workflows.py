# Generates daily-upgrade-report.json and daily-health-report.json (ASCII only).
import json
import os

SSH_CW = "n8n-ssh-cloud-worker"
SSH_CP = "n8n-ssh-k3s-cp"
TG = {
    "telegramApi": {
        "id": os.environ.get("N8N_TELEGRAM_CREDENTIAL_ID", "TELEGRAM_CREDENTIAL_ID"),
        "name": os.environ.get("N8N_TELEGRAM_CREDENTIAL_NAME", "Telegram lab bot"),
    }
}
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "TELEGRAM_CHAT_ID")

SCAN_CW = r"""sh -c '
echo "== cloud-worker =="
echo "kernel: $(uname -r)"
echo "upgradable: $(apt list --upgradable 2>/dev/null | grep -c upgradable)"
echo "oxid: $(oxid --version 2>/dev/null | head -1)"
echo "stategraph: $(stategraph --version 2>/dev/null | head -1)"
echo "uptime: $(uptime -p 2>/dev/null)"
df -h / | tail -1
echo "== lab VMs (OS package/kernel checks unavailable: no SSH or QEMU guest agent) =="
virsh list --all 2>/dev/null | tail -n +3
'"""

SCAN_CP_UPG = r"""sh -c '
echo "== k3s-cp =="
echo "kernel: $(uname -r)"
echo "upgradable: $(sudo -n dnf -q list --upgradable 2>/dev/null | tail -n +2 | wc -l)"
echo "k3s: $(k3s --version 2>/dev/null | head -1)"
df -h / | tail -1
echo "== nodes =="
sudo -n /usr/local/bin/kubectl get nodes --no-headers 2>/dev/null
echo "== Flux component images =="
sudo -n /usr/local/bin/kubectl -n flux-system get deployments -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[0].image --no-headers 2>/dev/null
'"""

SCAN_HEALTH = r"""sh -c '
echo "== nodes =="
sudo -n /usr/local/bin/kubectl get nodes --no-headers 2>/dev/null
echo "== kustomizations not Ready =="
sudo -n /usr/local/bin/kubectl -n flux-system get kustomizations --no-headers 2>/dev/null | grep -v " True" || echo "(all Ready)"
echo "== pods not running =="
BAD=$(sudo -n /usr/local/bin/kubectl get pods -A --no-headers 2>/dev/null | grep -v -E "Running|Completed" | head -10); if [ -z "$BAD" ]; then echo "(none)"; else echo "$BAD"; fi
echo "== certificates expiring within 14 days =="
NOW=$(date +%s); sudo -n /usr/local/bin/kubectl get certificates -A -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,EXP:.status.notAfterTime --no-headers 2>/dev/null | while read -r ns nm ex; do s=$(date -d "$ex" +%s 2>/dev/null); if [ -n "$s" ]; then d=$(( (s - NOW) / 86400 )); if [ "$d" -lt 14 ]; then echo "WARN $ns/$nm expires in ${d}d"; fi; fi; done; echo "(cert scan done)"
echo "== root disk =="
df -h / | tail -1
'"""


def build_report_js(header, scan_names):
    return (
        f"const scanNames = {json.dumps(scan_names)};\n"
        "const day = new Date().toISOString().slice(0, 10);\n"
        f"let text = '{header} ' + day + '\\n\\n';\n"
        "for (const name of scanNames) {\n"
        "  const result = $(name).first().json;\n"
        "  const out = (result.stdout || '').trim();\n"
        "  if (out) text += out + '\\n\\n';\n"
        "  const err = (result.stderr || '').trim();\n"
        "  if (err) text += '[stderr] ' + err.slice(0, 300) + '\\n\\n';\n"
        "  if (result.code !== undefined && Number(result.code) !== 0) text += '[exit code ' + result.code + ']\\n\\n';\n"
        "}\n"
        "return [{ json: { report: text.slice(0, 3800) } }];"
    )


def ssh_node(nid, name, cred, command, pos):
    return {
        "parameters": {
            "authentication": "privateKey",
            "resource": "command",
            "operation": "execute",
            "command": command,
            "cwd": "/home/kubeadmin" if cred == SSH_CP else "/root",
        },
        "credentials": {cred_type(cred): {"id": cred, "name": cred_name(cred)}},
        "id": nid,
        "name": name,
        "type": "n8n-nodes-base.ssh",
        "typeVersion": 1,
        "position": pos,
    }


def cred_type(cred):
    return "sshPrivateKey"


def cred_name(cred):
    return {
        SSH_CW: "cloud-worker root (oxid labs)",
        SSH_CP: "k3s-cp kubeadmin (health/upgrade)",
    }[cred]


def code_node(nid, name, js, pos):
    return {
        "parameters": {"mode": "runOnceForAllItems", "jsCode": js},
        "id": nid,
        "name": name,
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": pos,
    }


def build(name, wf_id, sched_name, hour, minute, scans, header, out_name):
    nodes = [
        {
            "parameters": {
                "rule": {
                    "interval": [
                        {
                            "field": "days",
                            "daysInterval": 1,
                            "triggerAtHour": hour,
                            "triggerAtMinute": minute,
                        }
                    ]
                }
            },
            "id": "trig-sched",
            "name": sched_name,
            "type": "n8n-nodes-base.scheduleTrigger",
            "typeVersion": 1.2,
            "position": [0, 0],
        },
        {
            "parameters": {},
            "id": "trig-manual",
            "name": "Manual run",
            "type": "n8n-nodes-base.manualTrigger",
            "typeVersion": 1,
            "position": [0, 220],
        },
    ]
    for i, (nid, sname, cred, cmd) in enumerate(scans):
        nodes.append(ssh_node(nid, sname, cred, cmd, [240, i * 200]))
    scan_names = [scan[1] for scan in scans]
    nodes.append(code_node("code-report", "Build report", build_report_js(header, scan_names), [500, 100]))
    nodes.append(
        {
            "parameters": {
                "chatId": TELEGRAM_CHAT_ID,
                "text": "={{ $json.report }}",
                "additionalFields": {},
            },
            "credentials": TG,
            "id": "tg-send",
            "name": "Send Telegram",
            "type": "n8n-nodes-base.telegram",
            "typeVersion": 1.2,
            "position": [720, 100],
        }
    )

    links = {}
    for trig in (sched_name, "Manual run"):
        links[trig] = {"main": [[{"node": scans[0][1], "type": "main", "index": 0}]]}
    for i, scan in enumerate(scans):
        next_node = scans[i + 1][1] if i + 1 < len(scans) else "Build report"
        links[scan[1]] = {"main": [[{"node": next_node, "type": "main", "index": 0}]]}
    links["Build report"] = {"main": [[{"node": "Send Telegram", "type": "main", "index": 0}]]}

    wf = {
        "name": name,
        "nodes": nodes,
        "connections": links,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "meta": {"templateCredsSetupCompleted": False},
    }
    if wf_id:
        wf["id"] = wf_id
    data = json.dumps(wf, indent=2, ensure_ascii=True)
    data.encode("ascii")  # fail loudly on non-ASCII
    path = os.path.join(os.path.dirname(__file__), out_name)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(data + "\n")
    print("wrote", path, len(data), "bytes")


build(
    "Daily upgrade report -> Telegram",
    "daily-upgrade-report",
    "Every day 7:00",
    7,
    0,
    [
        ("ssh-cw-upg", "Scan cloud-worker", SSH_CW, SCAN_CW),
        ("ssh-cp-upg", "Scan k3s-cp", SSH_CP, SCAN_CP_UPG),
    ],
    "Upgrade report",
    "daily-upgrade-report.json",
)

build(
    "Daily health report -> Telegram",
    "daily-health-report",
    "Every day 7:30",
    7,
    30,
    [("ssh-cp-health", "Health scan", SSH_CP, SCAN_HEALTH)],
    "Lab health report",
    "daily-health-report.json",
)