import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { type ActionFailure, type ChangeDetail, type ManagedAgent, useChangeAction } from "./changeRequests";
import { ChangeError, ChangeValue } from "./ChangeFeedback";
import { buildProposal, proposalDraft, rebasedDraft } from "./proposalDraft";

export type ProposalProps = {
  earlier?: ChangeDetail;
  onBusy: (busy: boolean) => void;
  onSuccess: (result: ChangeDetail) => void;
};

export type CachedDraft = { error?: ActionFailure; base?: ManagedAgent; draft: ReturnType<typeof proposalDraft> };
type EditorProps = ProposalProps & {
  cached?: CachedDraft;
  onDraft: (value: CachedDraft) => void;
  agent?: ManagedAgent;
  team: string;
  listFailed: boolean;
  onReload: () => void;
};

function hasMoved(agent?: ManagedAgent, base?: ManagedAgent, earlier?: ChangeDetail) {
  if (!agent) return false;
  return agent.version !== base?.version || (earlier !== undefined && earlier.made_from !== agent.version);
}

function Reconcile({
  agent,
  accepted,
  onAccept,
}: {
  agent: ManagedAgent;
  accepted: boolean;
  onAccept: (value: boolean) => void;
}) {
  const { t } = useTranslation("translation", { keyPrefix: "agents.changes" });
  return (
    <section className="grid min-w-0 gap-2">
      <p role="alert">{t("stale", { version: agent.version })}</p>
      <ChangeValue value={{ agent_card_params: agent.agent_card_params, litellm_params: agent.litellm_params }} />
      <label className="flex items-start gap-2">
        <input type="checkbox" checked={accepted} onChange={(e) => onAccept(e.target.checked)} />
        {t("reconcile", { version: agent.version })}
      </label>
    </section>
  );
}

function nextStep(error: ActionFailure, clear: () => void, onReload: () => void) {
  if (error.uncertain) return { label: "retry", run: clear } as const;
  if (!error.outdated) return undefined;
  const run = () => {
    clear();
    onReload();
  };
  return { label: "reload", run } as const;
}

function editorDraft({ cached, agent, earlier }: EditorProps) {
  const base = cached?.base ?? agent;
  const draft = cached?.draft ?? proposalDraft(base, earlier);
  const cardAllowed = !base || Object.keys(base.agent_card_params).length > 0;
  return { base, draft, cardAllowed };
}

export function ProposalEditor(props: EditorProps) {
  const { agent, earlier, team, listFailed, onBusy, onSuccess, onReload } = props;
  const { t } = useTranslation("translation", { keyPrefix: "agents.changes" });
  const { base, draft, cardAllowed } = editorDraft(props);
  const [accepted, setAccepted] = useState<number>();
  const action = useChangeAction(onSuccess, props.cached?.error);
  function clearWarning() {
    action.clearError();
    props.onDraft({ base, draft });
  }
  const moved = hasMoved(agent, base, earlier);
  const behind = Boolean(agent && listFailed);
  const result = buildProposal(draft, team, base, earlier);
  const reviewed = !moved || accepted === agent?.version;
  const canSend = team && reviewed && !behind;
  function accept(checked: boolean) {
    setAccepted(checked ? agent?.version : undefined);
    if (!checked) return;
    props.onDraft({ error: props.cached?.error, base: agent, draft: rebasedDraft(draft, base, agent, earlier) });
  }
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canSend || action.blocked || !("body" in result)) return;
    onBusy(true);
    try {
      const error = await action.send({ type: "propose", body: result.body });
      if (error?.uncertain || error?.outdated) props.onDraft({ base, draft, error });
    } finally {
      onBusy(false);
    }
  }

  function field(key: keyof typeof draft, type: "text" | "url" | "number" | "json" | "textarea" = "text") {
    const inputProps = {
      value: draft[key],
      disabled: action.busy,
      ...(type === "number" && { step: "any", min: 0 }),
      onChange: (e: React.ChangeEvent<HTMLTextAreaElement | HTMLInputElement>) =>
        props.onDraft({ error: props.cached?.error, base, draft: { ...draft, [key]: e.target.value } }),
    };
    return (
      <label className="grid min-w-0 gap-1">
        {t(`fields.${key}`)}
        {type === "json" || type === "textarea" ? (
          <Textarea
            {...inputProps}
            className={type === "json" ? "font-mono text-xs" : undefined}
            spellCheck={type !== "json"}
          />
        ) : (
          <Input {...inputProps} type={type} />
        )}
      </label>
    );
  }

  return (
    <form className="grid min-w-0 grid-cols-1 gap-4" onSubmit={submit}>
      {earlier && <RevisionHint earlier={earlier} />}
      {behind ? (
        <div role="alert">
          {t("listFailed")}
          <Button type="button" variant="link" onClick={onReload}>
            {t("retry")}
          </Button>
        </div>
      ) : (
        agent && moved && <Reconcile agent={agent} accepted={accepted === agent.version} onAccept={accept} />
      )}
      {agent ? <p>{t("base", { version: agent.version })}</p> : field("name")}
      {cardAllowed && (
        <>
          {field("description", "textarea")}
          {field("url", "url")}
          {!agent && (
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={draft.streaming === "true"}
                disabled={action.busy}
                onChange={(event) =>
                  props.onDraft({
                    error: props.cached?.error,
                    base,
                    draft: { ...draft, streaming: String(event.target.checked) },
                  })
                }
              />
              {t("fields.streaming")}
            </label>
          )}
        </>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        {field("model")}
        {field("cost", "number")}
      </div>
      <details open={Boolean(earlier)}>
        <summary className="cursor-pointer font-medium">{t("advanced")}</summary>
        <div className="mt-2 grid gap-3">
          <p className="text-sm text-muted-foreground">{t("advancedHint")}</p>
          {cardAllowed && field("skills", "json")}
          {field("options", "json")}
          {field("headers", "json")}
          {field("forward", "json")}
        </div>
      </details>
      {"invalid" in result && (
        <p role="status">
          {result.invalid === "empty" ? t("emptyChange") : t("invalid", { field: t(`fields.${result.invalid}`) })}
        </p>
      )}
      {action.error && <ChangeError error={action.error} next={nextStep(action.error, clearWarning, onReload)} />}
      <Button type="submit" disabled={!canSend || action.blocked || !("body" in result)}>
        {t("submit")}
      </Button>
    </form>
  );
}

function RevisionHint({ earlier }: { earlier: ChangeDetail }) {
  const { t } = useTranslation("translation", { keyPrefix: "agents.changes" });
  return (
    <>
      <p>{t("reviseHint")}</p>
      {earlier.note && (
        <blockquote className="border-l-2 pl-3 whitespace-pre-wrap break-all">{earlier.note}</blockquote>
      )}
    </>
  );
}
