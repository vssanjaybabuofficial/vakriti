import { useTranslation } from "react-i18next";
import { PauseCircle, ShieldAlert } from "lucide-react";
import { Badge } from "../../components/ui";
import type { RiskReason } from "../../api/types";
import { humanize, reasonTexts, riskTone, statusTone } from "../../lib/format";

export function StatusBadge({ status, kind = "case" }: { status: string | null | undefined; kind?: "case" | "doc" | "user" | "policy" | "flag" | "outcome" | "link" }) {
  const { t } = useTranslation();
  if (!status) return <Badge>—</Badge>;
  const label = t(`status.${kind}.${status}`, { defaultValue: humanize(status) });
  if (kind === "case" && status === "on_hold_review") return <Badge tone="warning" icon={PauseCircle}>{label}</Badge>;
  return <Badge tone={statusTone(status)}>{label}</Badge>;
}

export function RiskBadge({ score, reasons }: { score: number; reasons?: RiskReason[] }) {
  const { t } = useTranslation();
  const tone = riskTone(score);
  return (
    <Badge tone={tone === "neutral" ? "neutral" : tone} icon={ShieldAlert} title={reasonTexts(reasons).join("\n") || undefined}>
      {t("case.risk", { score: Math.round(score) })}
    </Badge>
  );
}
