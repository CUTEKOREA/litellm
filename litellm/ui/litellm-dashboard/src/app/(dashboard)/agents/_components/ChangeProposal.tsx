import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useTeams } from "@/app/(dashboard)/hooks/teams/useTeams";
import { Button } from "@/components/ui/button";
import { type ChangeDetail, useManagedAgents } from "./changeRequests";
import { ProposalEditor, type CachedDraft, type ProposalProps } from "./ProposalEditor";

function useTarget(team: string, earlier?: ChangeDetail) {
  const [target, setTarget] = useState(earlier?.made_from != null ? earlier.resource_id : "");
  const list = useManagedAgents(target, team);
  const agents = list.data ?? [];
  const found = agents.find((agent) => agent.agent_id === target);
  // A worker that has not loaded the agent yet leaves it out of the list, which must not cost the member their draft.
  const [known, setKnown] = useState({ team, agent: found });
  if (found && (found !== known.agent || team !== known.team)) setKnown({ team, agent: found });
  const selected = found ?? (known.team === team && known.agent?.agent_id === target ? known.agent : undefined);
  const unlisted = Boolean(target && !found);
  const lookupFailed = list.isError || (unlisted && list.isFetched);
  const showRetry = team && !selected && lookupFailed;
  const canReload = team && !target && !list.isError;
  return { list, agents, target, setTarget, selected, unlisted, showRetry, canReload };
}

export function ChangeProposal(props: ProposalProps & { userId: string }) {
  const { t } = useTranslation("translation", { keyPrefix: "agents.changes" });
  const { userId, earlier } = props;
  const teams = useTeams();
  const [team, setTeam] = useState(earlier?.team_id ?? "");
  const available = teams.data?.filter(
    (row) => !row.blocked && row.members_with_roles?.some((m) => m.user_id === userId),
  );
  const activeTeam = available?.some((row) => row.team_id === team) ? team : "";
  const { list, agents, target, setTarget, selected, unlisted, showRetry, canReload } = useTarget(activeTeam, earlier);
  const reload = () => void list.refetch();
  const [drafts, setDrafts] = useState(new Map<string, CachedDraft>());
  const draftKey = target ? JSON.stringify([activeTeam, target]) : "";
  const missing = Boolean(target && !selected);
  if (teams.isError && !teams.data) {
    return (
      <div role="alert">
        {t("teamsFailed")}
        <Button variant="link" onClick={() => void teams.refetch()}>
          {t("retry")}
        </Button>
      </div>
    );
  }
  if (!available) return <p role="status">{t("loading")}</p>;
  if (!available.length) return <p role="alert">{t("noTeams")}</p>;
  return (
    <div className="grid min-w-0 grid-cols-1 gap-4">
      <label className="grid min-w-0 gap-1">
        {t("team")}
        <select
          className="h-9 w-full min-w-0 rounded-md border bg-background py-1 pr-8 pl-2 text-sm"
          value={activeTeam}
          onChange={(e) => {
            setTeam(e.target.value);
            if (!earlier) setTarget("");
          }}
        >
          <option value="">{t("selectTeam")}</option>
          {available.map((row) => (
            <option key={row.team_id} value={row.team_id}>
              {row.team_alias || row.team_id}
            </option>
          ))}
        </select>
      </label>
      <label className="grid min-w-0 gap-1">
        {t("agent")}
        <select
          className="h-9 w-full min-w-0 rounded-md border bg-background py-1 pr-8 pl-2 text-sm"
          disabled={!activeTeam || !list.isFetched || Boolean(earlier)}
          value={target}
          onChange={(e) => setTarget(e.target.value)}
        >
          <option value="">{t("create")}</option>
          {unlisted && <option value={target}>{target}</option>}
          {agents.map((agent) => (
            <option key={agent.agent_id} value={agent.agent_id}>
              {agent.agent_name} · {t("version", { version: agent.version })}
            </option>
          ))}
        </select>
      </label>
      {canReload && (
        <Button variant="link" type="button" disabled={list.isFetching} onClick={reload}>
          {t("reload")}
        </Button>
      )}
      {showRetry && (
        <div role="alert">
          {t("listFailed")}
          <Button variant="link" onClick={reload}>
            {t("retry")}
          </Button>
        </div>
      )}
      {!missing && (
        <ProposalEditor
          key={draftKey}
          cached={drafts.get(draftKey)}
          onDraft={(draft) => setDrafts((saved) => new Map(saved).set(draftKey, draft))}
          {...props}
          agent={selected}
          listFailed={list.isError || unlisted}
          onReload={reload}
          team={activeTeam}
        />
      )}
    </div>
  );
}
