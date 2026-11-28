# Response playbook policy

*Applies to the SOC Copilot's response playbooks (`soc/copilot/playbooks.py`). All actions are simulated: they change enforcement tables in `data/processed/soar.sqlite`, never a real system.*

## Principles

1. **The Copilot proposes, a human decides.** The agent has no write tools. Its recommendations become *proposals*, and only a named analyst can approve one. The identities `copilot`, `agent` and `system` can never approve, and nobody can approve their own proposal.
2. **One decision per action.** A proposal has exactly one target. "Disable deploy, admin, root" becomes three proposals that are approved or rejected separately.
3. **Least disruption that contains the threat.** Prefer blocking an external IP or disabling one account over isolating a server.
4. **Everything is reversible and logged.** Every executed action stores what it changed, so it can be rolled back exactly. Every step is written to the audit log.

## The four playbooks

| Playbook | Allowed targets | Refused | Approvals | Rollback |
|---|---|---|---|---|
| `block_ip` | public IP addresses | internal (RFC1918) IPs → use `isolate_host`; PayRah's own egress/office IP `182.180.44.10` | 1 analyst | remove from firewall blocklist |
| `disable_account` | an employee in the HR directory, or a local account seen in the logs (including accounts the attacker created, e.g. `svc_backup`) | unknown accounts; lists | 1 analyst | re-enable in the IdP |
| `isolate_host` | a PayRah asset in the CMDB | non-assets; VPN client addresses | **2 approvals, one by a senior analyst** for crown-jewel hosts (criticality 4: `pay-api-01/02`, `pay-db-01`), because isolating them stops payments; 1 otherwise | release from EDR isolation |
| `quarantine_email` | an existing email event (`payrah-emails/<id>`) | anything that is not a stored email | 1 analyst | release from quarantine |

A duplicate active action on the same target is refused. A recommendation the policy refuses is shown to the analyst together with the reason. It is never dropped silently.

## Life cycle and audit trail

```
proposed ──approve──► executed ──rollback──► rolled_back
    └──────reject──► rejected
```

| Audit event | Recorded fields |
|---|---|
| `playbook_proposed` | proposer, playbook, target, incident, approvals needed |
| `playbook_approved` | approver, role, approvals so far / needed |
| `playbook_executed` | enforcement table changed, `simulated: true` |
| `playbook_rejected` / `playbook_rolled_back` | who, note |

The audit log (`data/processed/audit_log.jsonl`, also visible in the analyst app) also records every Copilot tool call, including prompt-injection hits, and every threat-hunting query.

## Roles

| Role | Can |
|---|---|
| analyst | approve / reject / roll back non-crown-jewel actions; be the first approver of a crown-jewel action |
| senior | everything an analyst can, plus be the required senior approver for crown-jewel isolation |

Roles are assigned on the server (`SOC_ANALYSTS`), never taken from the client.

## When to use which playbook (guidance)

| Situation | First action | Then |
|---|---|---|
| Successful login after brute force | `block_ip` (source), `disable_account` (the account that was logged into) | review accounts it created → `disable_account` |
| Account takeover from abroad | `disable_account`, `block_ip` (attacker IPs) | force password reset + MFA re-enrolment (manual) |
| Data exfiltration in progress | `block_ip` (destination) | `disable_account`, `quarantine_email` for mail exfiltration |
| Phishing campaign | `quarantine_email` for every copy | "Report phishing" retrains the filter and blocklists the domain |
| Compromised server | `isolate_host` (needs 2 approvals for crown jewels) | forensic image before re-imaging |
