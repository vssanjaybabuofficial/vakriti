import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Bell, BellDot, Check } from "lucide-react";
import { api } from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { casePath } from "../../auth/guards";
import type { Notification } from "../../api/types";
import { Button, Card, EmptyState, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { formatDateTime } from "../../lib/format";

const PAGE = 30;

export default function NotificationsPage() {
  const { t, i18n } = useTranslation();
  const { me } = useAuth();
  const qc = useQueryClient();
  const [limit, setLimit] = useState(PAGE);
  const list = useQuery({ queryKey: ["notifications"], queryFn: () => api.notifications() });
  const read = useMutation({
    mutationFn: (id: string) => api.readNotification(id),
    onMutate: (id) => qc.setQueryData<Notification[]>(["notifications"], (old) => old?.map((n) => (n.id === id ? { ...n, read: true } : n))),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  return (
    <div className="page">
      <PageHeader title={t("notifications.title")} description={t("notifications.subtitle")} />
      <Card>
        <QueryView query={list} skeleton={<Skeleton lines={4} />} isEmpty={(d) => d.length === 0}
          empty={<EmptyState icon={Bell} title={t("notifications.empty")}>{t("notifications.emptyBody")}</EmptyState>}>
          {(items) => (
            <>
            <ul className="list">
              {items.slice(0, limit).map((n) => (
                <li key={n.id} className={`list-row static${n.read ? "" : " unread"}`}>
                  {n.read ? <Bell aria-hidden size={20} className="muted" /> : <BellDot aria-hidden size={20} className="accent-icon" />}
                  <span className="list-main">
                    <span className="list-title">
                      {n.title || t("notifications.update")}
                      {!n.read && <span className="sr-only"> ({t("notifications.unread")})</span>}
                    </span>
                    {n.body && <span className="list-note">{n.body}</span>}
                    <span className="list-time">{formatDateTime(n.created_at, i18n.language)}</span>
                  </span>
                  <span className="list-side">
                    {n.case_id && <Link className="link" to={casePath(me?.role, n.case_id)}>{t("notifications.openCase")}</Link>}
                    {!n.read && <Button size="sm" variant="ghost" icon={Check} onClick={() => read.mutate(n.id)}>{t("notifications.markRead")}</Button>}
                  </span>
                </li>
              ))}
            </ul>
            {items.length > limit && (
              <div className="row-center list-more">
                <Button variant="secondary" onClick={() => setLimit((l) => l + PAGE)}>{t("notifications.showOlder", { count: items.length - limit })}</Button>
              </div>
            )}
            </>
          )}
        </QueryView>
      </Card>
    </div>
  );
}
