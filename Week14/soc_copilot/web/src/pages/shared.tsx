import { ArrowUpCircle, DoorOpen, FolderOpen, KeyRound, Pin, Upload, Compass, Cog, Zap, Ban, UserX, MonitorX, MailX } from "lucide-react";

const TACTIC_ICON: Record<string, typeof KeyRound> = {
  "credential-access": KeyRound, "initial-access": DoorOpen, persistence: Pin, "privilege-escalation": ArrowUpCircle,
  collection: FolderOpen, exfiltration: Upload, discovery: Compass, execution: Cog, impact: Zap,
};
export function TacticIcon({ tactic, size = 14 }: { tactic: string; size?: number }) {
  const I = TACTIC_ICON[tactic] ?? Zap;
  return <I size={size} />;
}
export function TacticChip({ tactic }: { tactic: string }) {
  return <span className="chip"><TacticIcon tactic={tactic} />{tactic.replace(/-/g, " ")}</span>;
}

const PB_ICON: Record<string, typeof Ban> = { block_ip: Ban, disable_account: UserX, isolate_host: MonitorX, quarantine_email: MailX };
export function PlaybookIcon({ name, size = 18 }: { name: string; size?: number }) {
  const I = PB_ICON[name] ?? Zap;
  return <I size={size} />;
}
export const pbLabel = (p: string) => p.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
