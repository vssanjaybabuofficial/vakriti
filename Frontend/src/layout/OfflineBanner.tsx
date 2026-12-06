import { useTranslation } from "react-i18next";
import { WifiOff } from "lucide-react";
import { useOnline } from "../lib/useOnline";

export function OfflineBanner() {
  const online = useOnline();
  const { t } = useTranslation();
  if (online) return null;
  return (
    <div className="offline-banner" role="status">
      <WifiOff aria-hidden size={18} />
      <span>{t("state.offlineBanner")}</span>
    </div>
  );
}
