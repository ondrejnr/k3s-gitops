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
DNF_LIST=$(dnf -q list --upgrades 2>&1); DNF_RC=$?
if [ "$DNF_RC" -eq 0 ]; then
  DNF_PACKAGES=$(printf "%s\n" "$DNF_LIST" | tail -n +2 | head -n 8)
  DNF_COUNT=$(printf "%s\n" "$DNF_LIST" | tail -n +2 | grep -c . || true)
  echo "upgradable: $DNF_COUNT"
  echo "== pending packages =="
  if [ -n "$DNF_PACKAGES" ]; then printf "%s\n" "$DNF_PACKAGES"; else echo "(none)"; fi
else
  echo "upgradable: unknown"
  echo "== pending packages =="
  echo "CHECK ERROR: $DNF_LIST"
fi
echo "== software and uptime =="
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
DNF_LIST=$(sudo -n dnf -q list --upgrades 2>&1); DNF_RC=$?
if [ "$DNF_RC" -eq 0 ]; then
  DNF_PACKAGES=$(printf "%s\n" "$DNF_LIST" | tail -n +2 | head -n 8)
  DNF_COUNT=$(printf "%s\n" "$DNF_LIST" | tail -n +2 | grep -c . || true)
  echo "upgradable: $DNF_COUNT"
  echo "== pending packages =="
  if [ -n "$DNF_PACKAGES" ]; then printf "%s\n" "$DNF_PACKAGES"; else echo "(none)"; fi
else
  echo "upgradable: unknown"
  echo "== pending packages =="
  echo "CHECK ERROR: $DNF_LIST"
fi
echo "== runtime details =="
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
echo "== Flux kustomizations =="
sudo -n /usr/local/bin/kubectl -n flux-system get kustomizations -o custom-columns=NAME:.metadata.name,READY:.status.conditions[0].status,REASON:.status.conditions[0].reason --no-headers 2>/dev/null
echo "== pods not running =="
BAD=$(sudo -n /usr/local/bin/kubectl get pods -A --no-headers 2>/dev/null | grep -v -E "Running|Completed" | head -10); if [ -z "$BAD" ]; then echo "(none)"; else echo "$BAD"; fi
echo "== certificates =="
sudo -n /usr/local/bin/kubectl get certificates -A -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,READY:.status.conditions[0].status,EXPIRES:.status.notAfter --no-headers 2>/dev/null
echo "== root disk =="
df -h / | tail -1
'"""


def build_report_js(header, scan_names):
    js = r"""const scanNames = __SCAN_NAMES__;
const title = __HEADER__;
const isHealth = __IS_HEALTH__;
const okIcon = String.fromCodePoint(0x2705);
const warnIcon = String.fromCodePoint(0x26a0, 0xfe0f);
const bullet = String.fromCodePoint(0x2022);
const esc = (value) => String(value == null ? '' : value).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const now = new Intl.DateTimeFormat('sk-SK', {timeZone:'Europe/Bratislava', dateStyle:'medium', timeStyle:'short'}).format(new Date());
const outputs = {};
const executionWarnings = [];

function sectionsFor(output) {
  const sections = {};
  let current = 'General';
  sections[current] = [];
  for (const line of String(output || '').split(/\r?\n/)) {
    const heading = line.match(/^== (.*) ==$/);
    if (heading) {
      current = heading[1];
      sections[current] = [];
    } else if (line.trim()) {
      sections[current].push(line.trim());
    }
  }
  return sections;
}

function getSection(sections, prefix) {
  const key = Object.keys(sections).find((value) => value === prefix || value.startsWith(prefix));
  return key ? sections[key] : [];
}

function valueOf(lines, key) {
  const row = lines.find((line) => line.startsWith(key + ':'));
  return row ? row.slice(key.length + 1).trim() : '';
}

function countOf(lines, key) {
  const value = valueOf(lines, key);
  return /^\d+$/.test(value) ? Number(value) : null;
}

function diskOf(lines) {
  const row = lines.find((line) => /\/dev\/\S+/.test(line) && /\d+%\s+\/$/.test(line));
  if (!row) return null;
  const fields = row.split(/\s+/);
  return {device: fields[0], total: fields[1], used: fields[2], percent: Number((fields[4] || '').replace('%',''))};
}

function diskText(disk) {
  return disk ? `${disk.percent}% využitých (${esc(disk.used)} z ${esc(disk.total)})` : 'údaje nie sú dostupné';
}

function packageLines(lines) {
  return lines.filter((line) => line !== '(none)');
}

function appendPackages(parts, label, count, lines) {
  if (lines.some((line) => line.startsWith('CHECK ERROR:'))) {
    parts.push(`<b>Kontrola balíkov:</b> ${warnIcon} ${esc(lines.join(' ').slice(0, 250))}`);
    return;
  }
  if (count === 0) {
    parts.push(`<b>Aktualizácie:</b> ${okIcon} nič nečaká`);
    return;
  }
  if (count == null) {
    parts.push(`<b>Aktualizácie:</b> ${warnIcon} počet nie je dostupný`);
    return;
  }
  const rows = packageLines(lines).slice(0, 6);
  parts.push(`<b>Aktualizácie:</b> ${warnIcon} čaká ${count} balíkov`);
  for (const row of rows) parts.push(`${bullet} <code>${esc(row)}</code>`);
  if (count > rows.length) parts.push(`<i>…a ďalších ${count - rows.length}</i>`);
}

function nodeRow(line) {
  const fields = line.split(/\s+/);
  if (fields.length < 2) return `${bullet} ${esc(line)}`;
  const ready = fields[1] === 'Ready';
  const icon = ready ? okIcon : warnIcon;
  const version = fields.length > 4 ? ` · ${esc(fields[4])}` : '';
  const role = fields[2] && fields[2] !== '<none>' ? ` · ${esc(fields[2])}` : '';
  return `${bullet} <b>${esc(fields[0])}</b> ${icon} ${esc(fields[1])}${role}${version}`;
}

function updateReport() {
  const cw = outputs[scanNames[0]] || {};
  const cp = outputs[scanNames[1]] || {};
  const cwHost = getSection(cw, 'cloud-worker');
  const cpHost = getSection(cp, 'k3s-cp');
  const cwDetails = getSection(cw, 'software and uptime');
  const cpDetails = getSection(cp, 'runtime details');
  const cwCount = countOf(cwHost, 'upgradable');
  const cpCount = countOf(cpHost, 'upgradable');
  const countKnown = cwCount != null && cpCount != null;
  const total = countKnown ? cwCount + cpCount : null;
  const cwPackages = getSection(cw, 'pending packages');
  const cpPackages = getSection(cp, 'pending packages');
  const errors = executionWarnings.concat(cwPackages.filter((x) => x.startsWith('CHECK ERROR:')), cpPackages.filter((x) => x.startsWith('CHECK ERROR:')));
  const parts = [`<b>☀️ Denná kontrola aktualizácií</b>`, `<i>${esc(now)}</i>`, ''];
  if (errors.length) parts.push(`<b>Výsledok:</b> ${warnIcon} niektoré kontroly treba preveriť`);
  else if (total === 0) parts.push(`<b>Výsledok:</b> ${okIcon} nie sú dostupné aktualizácie`);
  else if (total != null) parts.push(`<b>Výsledok:</b> ${warnIcon} čaká ${total} aktualizácií`);
  else parts.push(`<b>Výsledok:</b> ${warnIcon} počet aktualizácií sa nepodarilo zistiť`);
  parts.push('');

  for (const [name, host, packages] of [['cloud-worker', cwHost, cwPackages], ['k3s-cp', cpHost, cpPackages]]) {
    const count = countOf(host, 'upgradable');
    const details = name === 'cloud-worker' ? cwDetails : cpDetails;
    const disk = diskOf(details);
    parts.push(`<b>💻 ${esc(name)}</b>`);
    appendPackages(parts, name, count, packages);
    const kernel = valueOf(host, 'kernel');
    if (kernel) parts.push(`<b>Jadro:</b> <code>${esc(kernel)}</code>`);
    if (name === 'cloud-worker') {
      const oxid = valueOf(details, 'oxid');
      const stategraph = valueOf(details, 'stategraph');
      const uptime = valueOf(details, 'uptime');
      if (oxid) parts.push(`<b>oxid:</b> <code>${esc(oxid)}</code> · <b>Stategraph:</b> <code>${esc(stategraph || 'unknown')}</code>`);
      if (uptime) parts.push(`<b>Beží už:</b> ${esc(uptime.replace(/^up /, ''))}`);
    } else {
      const k3s = valueOf(details, 'k3s');
      if (k3s) parts.push(`<b>K3s:</b> <code>${esc(k3s.replace(/^k3s version /, ''))}</code>`);
    }
    if (disk) parts.push(`<b>Disk /:</b> ${diskText(disk)}`);

    if (name === 'k3s-cp') {
      const nodes = getSection(cp, 'nodes');
      const flux = getSection(cp, 'Flux component images');
      if (nodes.length) {
        parts.push('<b>K3s uzly</b>');
        for (const line of nodes) parts.push(nodeRow(line));
      }
      if (flux.length) {
        parts.push('<b>Flux komponenty</b>');
        for (const line of flux) {
          const fields = line.split(/\s+/);
          if (fields.length >= 2) {
            const image = fields[1].split('@')[0];
            const version = image.slice(image.lastIndexOf(':') + 1);
            parts.push(`${bullet} <code>${esc(fields[0])}</code> · <code>${esc(version)}</code>`);
          }
        }
      }
    }

    if (name === 'cloud-worker') {
      const vms = getSection(cw, 'lab VMs');
      if (vms.length) {
        parts.push('<b>Lab virtuálne stroje</b>');
        for (const line of vms) {
          const fields = line.split(/\s+/);
          if (fields.length >= 3 && /^\d+$/.test(fields[0])) {
            const state = fields.slice(2).join(' ');
            const stateText = state === 'running' ? `${okIcon} beží` : `${warnIcon} ${state === 'shut off' ? 'vypnutý' : esc(state)}`;
            parts.push(`${bullet} ${esc(fields[1])}: ${stateText}`);
          }
        }
        parts.push('<i>Kontrola OS týchto VM vyžaduje SSH alebo QEMU guest agent.</i>');
      }
    }
    parts.push('');
  }

  if (executionWarnings.length) {
    parts.push(`<b>Warnings</b>`);
    for (const warning of executionWarnings) parts.push(`${bullet} ${esc(warning.slice(0, 250))}`);
  }
  return parts.join('\n').slice(0, 3900);
}

function healthReport() {
  const sourceName = scanNames[0];
  const data = outputs[sourceName] || {};
  const nodes = getSection(data, 'nodes');
  const flux = getSection(data, 'Flux kustomizations');
  const pods = getSection(data, 'pods not running').filter((line) => line !== '(none)');
  const certRows = getSection(data, 'certificates');
  const disk = diskOf(getSection(data, 'root disk'));
  const nodeStates = nodes.map((line) => line.split(/\s+/));
  const readyNodes = nodeStates.filter((fields) => fields[1] === 'Ready').length;
  const fluxStates = flux.map((line) => line.split(/\s+/));
  const readyFlux = fluxStates.filter((fields) => fields[1] === 'True').length;
  const certs = certRows.map((line) => {
    const fields = line.split(/\s+/);
    const expires = fields[3] || '';
    const days = expires ? Math.ceil((Date.parse(expires) - Date.now()) / 86400000) : null;
    return {namespace: fields[0] || '', name: fields[1] || '', ready: fields[2] || '', expires, days};
  }).filter((cert) => cert.name);
  const certAlerts = certs.filter((cert) => cert.ready !== 'True' || cert.days == null || cert.days <= 14);
  const soon = certs.filter((cert) => cert.days != null).sort((a,b) => a.days-b.days)[0];
  const diskWarning = disk && disk.percent >= 85;
  const incomplete = !nodes.length || !flux.length || !certs.length || !disk;
  const healthy = !executionWarnings.length && !incomplete && readyNodes === nodes.length && readyFlux === flux.length && !pods.length && !certAlerts.length && !diskWarning;
  const parts = [`<b>🩺 Denná kontrola stavu</b>`, `<i>${esc(now)}</i>`, ''];
  parts.push(`<b>Celkový stav:</b> ${healthy ? okIcon + ' všetko vyzerá v poriadku' : warnIcon + ' treba skontrolovať upozornenia nižšie'}`);
  parts.push(`<b>Prehľad:</b> Uzly ${readyNodes}/${nodes.length} Ready · Flux ${readyFlux}/${flux.length} Ready · problémové pody ${pods.length} · certifikáty do 14 dní ${certAlerts.filter((c) => c.days != null && c.days <= 14).length}${disk ? ` · disk ${disk.percent}%` : ''}`);
  parts.push('');

  parts.push(`<b>Uzly (${readyNodes}/${nodes.length} Ready)</b>`);
  if (nodes.length) for (const line of nodes) parts.push(nodeRow(line));
  else parts.push(`${warnIcon} údaje o uzloch sa nepodarilo načítať`);

  parts.push('', `<b>Flux aplikácie (${readyFlux}/${flux.length} Ready)</b>`);
  if (flux.length) {
    const listed = fluxStates.filter((fields) => fields[1] !== 'True');
    if (listed.length) for (const fields of listed) parts.push(`${bullet} ${warnIcon} <code>${esc(fields[0])}</code> — ${esc(fields[1] || 'unknown')}${fields[2] ? ` (${esc(fields[2])})` : ''}`);
    else parts.push(`${okIcon} všetky ${flux.length} sú Ready`);
  } else parts.push(`${warnIcon} stav Flux aplikácií sa nepodarilo načítať`);

  parts.push('', '<b>Problémové pody</b>');
  if (pods.length) for (const line of pods) parts.push(`${bullet} <code>${esc(line)}</code>`);
  else parts.push(`${okIcon} žiadne`);

  parts.push('', '<b>Certifikáty</b>');
  if (certs.length) {
    for (const cert of certs) {
      const daysText = cert.days == null ? 'dátum expirácie neznámy' : cert.days < 0 ? `expiruje ${Math.abs(cert.days)} dní po termíne` : `o ${cert.days} dní`;
      const icon = cert.ready === 'True' && cert.days > 14 ? okIcon : warnIcon;
      const date = cert.expires ? new Date(cert.expires).toLocaleDateString('sk-SK', {timeZone:'Europe/Bratislava'}) : 'unknown';
      parts.push(`${bullet} ${icon} <code>${esc(cert.namespace)}/${esc(cert.name)}</code> — ${esc(date)} (${esc(daysText)})`);
    }
  } else parts.push(`${warnIcon} certifikáty sa nepodarilo načítať`);

  parts.push('', '<b>Disk /</b>');
  if (disk) parts.push(`${diskWarning ? warnIcon : okIcon} ${esc(disk.device)} — ${diskText(disk)}`);
  else parts.push(`${warnIcon} údaje o disku sa nepodarilo načítať`);

  if (executionWarnings.length) {
    parts.push('', '<b>Chyby pri kontrole</b>');
    for (const warning of executionWarnings) parts.push(`${bullet} ${esc(warning.slice(0, 250))}`);
  }
  return parts.join('\n').slice(0, 3900);
}

for (const name of scanNames) {
  const result = $(name).first().json;
  outputs[name] = sectionsFor(result.stdout || '');
  const stderr = (result.stderr || '').trim();
  if (stderr) executionWarnings.push(`${name}: ${stderr}`);
  if (result.code !== undefined && Number(result.code) !== 0) executionWarnings.push(`${name}: exit code ${result.code}`);
}

return [{json:{report:isHealth ? healthReport() : updateReport()}}];
"""
    return (
        js.replace("__SCAN_NAMES__", json.dumps(scan_names))
        .replace("__HEADER__", json.dumps(header))
        .replace("__IS_HEALTH__", "true" if header == "Lab health report" else "false")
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
                "additionalFields": {"parse_mode": "HTML", "appendAttribution": False},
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