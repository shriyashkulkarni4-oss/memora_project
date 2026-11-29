import { Coins, Cpu, KeyRound, Save, ShieldAlert, UserCheck } from 'lucide-react';
import { useEffect, useState } from 'react';
import type { AdminAIBudgets, AdminAIRuntimeUpdate, AIProviderPresetOption } from '../types/api';

interface Props {
  data: AdminAIBudgets | null;
  unavailableMessage?: string;
  onSaveRuntime: (payload: AdminAIRuntimeUpdate) => Promise<void>;
  onSaveUserLimit: (userId: string, limit: number | null) => Promise<void>;
}

function formatNumber(value: number | null | undefined) {
  if (value === null || value === undefined) return 'Unlimited';
  return value.toLocaleString();
}

export default function AICostBudgetsPanel({
  data,
  unavailableMessage,
  onSaveRuntime,
  onSaveUserLimit,
}: Props) {
  const [preset, setPreset] = useState('ollama');
  const [provider, setProvider] = useState<AdminAIRuntimeUpdate['provider']>('ollama');
  const [model, setModel] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [planName, setPlanName] = useState('');
  const [externalAllowed, setExternalAllowed] = useState(false);
  const [dailyTokenBudget, setDailyTokenBudget] = useState('0');
  const [monthlyTokenBudget, setMonthlyTokenBudget] = useState('0');
  const [dailyCostBudget, setDailyCostBudget] = useState('0');
  const [monthlyCostBudget, setMonthlyCostBudget] = useState('0');
  const [perUserDailyQuota, setPerUserDailyQuota] = useState('0');
  const [userLimits, setUserLimits] = useState<Record<string, string>>({});
  const [savingRuntime, setSavingRuntime] = useState(false);
  const [savingUserId, setSavingUserId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState('');

  useEffect(() => {
    if (!data) return;
    setPreset(data.active_preset);
    setProvider((data.provider as AdminAIRuntimeUpdate['provider']) || 'ollama');
    setModel(data.model || '');
    setBaseUrl(data.base_url || '');
    setPlanName(data.plan_name || '');
    setExternalAllowed(data.external_content_allowed);
    setDailyTokenBudget(String(data.budgets.daily_token_budget));
    setMonthlyTokenBudget(String(data.budgets.monthly_token_budget));
    setDailyCostBudget(String(data.budgets.daily_cost_budget_usd));
    setMonthlyCostBudget(String(data.budgets.monthly_cost_budget_usd));
    setPerUserDailyQuota(String(data.budgets.per_user_daily_token_quota));
    const nextLimits: Record<string, string> = {};
    for (const u of data.users) {
      nextLimits[u.user_id] = u.daily_token_limit !== null ? String(u.daily_token_limit) : '';
    }
    setUserLimits(nextLimits);
  }, [data]);

  if (!data) {
    return (
      <section className="admin-panel" aria-labelledby="ai-budgets-heading">
        <div className="section-heading">
          <div><Coins size={19} /><h2 id="ai-budgets-heading">AI Cost, Tokens &amp; Budgets</h2></div>
          <span className="status-badge disabled">Unavailable</span>
        </div>
        <div className="admin-empty">{unavailableMessage || 'AI budget data is unavailable.'}</div>
      </section>
    );
  }

  const selectedPreset: AIProviderPresetOption | undefined = data.presets.find((p) => p.preset === preset);

  const handlePresetChange = (nextPreset: string) => {
    setPreset(nextPreset);
    const match = data.presets.find((p) => p.preset === nextPreset);
    if (match) {
      setProvider(match.provider);
      setBaseUrl(match.default_base_url);
      setModel(match.default_model);
      setPlanName(match.plan_name);
      setExternalAllowed(match.external);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingRuntime(true);
    setFeedback('');
    try {
      await onSaveRuntime({
        active_preset: preset,
        provider,
        model: model.trim(),
        base_url: baseUrl.trim() || null,
        api_key: apiKey.trim() || null,
        plan_name: planName.trim() || null,
        external_content_allowed: externalAllowed,
        daily_token_budget: Math.max(0, Number.parseInt(dailyTokenBudget || '0', 10) || 0),
        monthly_token_budget: Math.max(0, Number.parseInt(monthlyTokenBudget || '0', 10) || 0),
        daily_cost_budget_usd: Math.max(0, Number.parseFloat(dailyCostBudget || '0') || 0),
        monthly_cost_budget_usd: Math.max(0, Number.parseFloat(monthlyCostBudget || '0') || 0),
        per_user_daily_token_quota: Math.max(0, Number.parseInt(perUserDailyQuota || '0', 10) || 0),
      });
      setApiKey('');
      setFeedback('Active AI model, credentials, and token budgets updated for all users.');
    } finally {
      setSavingRuntime(false);
    }
  };

  const handleUserLimitSave = async (userId: string, clear = false) => {
    setSavingUserId(userId);
    setFeedback('');
    try {
      const raw = (userLimits[userId] ?? '').trim();
      const parsed = clear || raw === '' ? null : Math.max(0, Number.parseInt(raw, 10) || 0);
      await onSaveUserLimit(userId, parsed);
      setFeedback('Updated per-user daily token limit.');
    } finally {
      setSavingUserId(null);
    }
  };

  return (
    <div className="admin-ai-budgets">
      <section className="admin-metrics" aria-label="Token and cost summary">
        <div>
          <Coins size={18} />
          <span>Today Tokens</span>
          <strong>{data.usage.today_tokens.toLocaleString()}</strong>
          <small>Remaining: {formatNumber(data.usage.remaining_daily_tokens)}</small>
        </div>
        <div>
          <Coins size={18} />
          <span>Month Tokens</span>
          <strong>{data.usage.month_tokens.toLocaleString()}</strong>
          <small>Remaining: {formatNumber(data.usage.remaining_monthly_tokens)}</small>
        </div>
        <div>
          <Cpu size={18} />
          <span>Active Provider / Plan</span>
          <strong>{data.model || data.provider}</strong>
          <small>{data.plan_name || data.provider}</small>
        </div>
        <div>
          <ShieldAlert size={18} />
          <span>Month Spend</span>
          <strong>${data.usage.month_cost_usd.toFixed(4)}</strong>
          <small>
            {data.usage.remaining_monthly_cost_usd !== null
              ? `Remaining: $${data.usage.remaining_monthly_cost_usd.toFixed(4)}`
              : 'Budget: Unlimited'}
          </small>
        </div>
      </section>

      <div className="admin-guardrail-note" role="note">
        <ShieldAlert size={16} />
        <span>
          <strong>Token Guardrail Active:</strong> When global or per-user daily tokens are exhausted,
          items automatically receive a deterministic fallback summary instead of failing.
        </span>
      </div>

      {feedback && <div className="admin-backup-result" role="status">{feedback}</div>}

      <section className="admin-panel" aria-labelledby="ai-runtime-heading">
        <div className="section-heading">
          <div><Cpu size={19} /><h2 id="ai-runtime-heading">Active Model, Credentials &amp; Global Budgets</h2></div>
          <span className={`status-badge ${data.api_key_configured || provider === 'ollama' ? 'active' : 'warning'}`}>
            {provider === 'ollama' ? 'Local' : data.api_key_configured ? 'API Key Saved' : 'API Key Needed'}
          </span>
        </div>

        <form className="admin-runtime-form" onSubmit={(e) => void handleSubmit(e)}>
          <div className="admin-form-grid">
            <label>
              <span>AI Service Provider</span>
              <select value={preset} onChange={(e) => handlePresetChange(e.target.value)}>
                {data.presets.map((item) => (
                  <option key={item.preset} value={item.preset}>{item.label}</option>
                ))}
              </select>
            </label>

            <label>
              <span>Model</span>
              <input
                list="admin-model-suggestions"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder={selectedPreset?.default_model || 'gemini-2.0-flash'}
                required
              />
              <datalist id="admin-model-suggestions">
                {(selectedPreset?.available_models || []).map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>

            <label>
              <span>Endpoint Base URL</span>
              <input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder={selectedPreset?.default_base_url || 'https://...'}
              />
            </label>

            <label>
              <span><KeyRound size={13} /> API Key {data.api_key_configured && provider !== 'ollama' ? '(leave blank to keep saved)' : ''}</span>
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={provider === 'ollama' ? 'Not required for local Ollama' : 'Enter provider API key'}
                disabled={provider === 'ollama'}
              />
            </label>

            <label>
              <span>Provider Plan Label</span>
              <input
                value={planName}
                onChange={(e) => setPlanName(e.target.value)}
                placeholder="e.g. Gemini Pay-as-you-go"
              />
            </label>

            <label>
              <span>Default Per-User Daily Token Limit (0 = unlimited)</span>
              <input
                type="number"
                min={0}
                value={perUserDailyQuota}
                onChange={(e) => setPerUserDailyQuota(e.target.value)}
              />
            </label>

            <label>
              <span>Global Daily Token Budget (0 = unlimited)</span>
              <input
                type="number"
                min={0}
                value={dailyTokenBudget}
                onChange={(e) => setDailyTokenBudget(e.target.value)}
              />
            </label>

            <label>
              <span>Global Monthly Token Budget (0 = unlimited)</span>
              <input
                type="number"
                min={0}
                value={monthlyTokenBudget}
                onChange={(e) => setMonthlyTokenBudget(e.target.value)}
              />
            </label>

            <label>
              <span>Daily Cost Budget USD (0 = unlimited)</span>
              <input
                type="number"
                min={0}
                step="0.01"
                value={dailyCostBudget}
                onChange={(e) => setDailyCostBudget(e.target.value)}
              />
            </label>

            <label>
              <span>Monthly Cost Budget USD (0 = unlimited)</span>
              <input
                type="number"
                min={0}
                step="0.01"
                value={monthlyCostBudget}
                onChange={(e) => setMonthlyCostBudget(e.target.value)}
              />
            </label>
          </div>

          <label className="admin-checkbox-row">
            <input
              type="checkbox"
              checked={externalAllowed}
              onChange={(e) => setExternalAllowed(e.target.checked)}
            />
            <span>Allow external cloud AI processing for all users (required for Gemini / OpenAI / OpenRouter)</span>
          </label>

          <div className="admin-form-actions">
            <button className="button primary" type="submit" disabled={savingRuntime}>
              <Save size={15} />
              {savingRuntime ? 'Applying...' : 'Apply Model & Budgets to All Users'}
            </button>
          </div>
        </form>
      </section>

      <section className="admin-panel" aria-labelledby="ai-user-quotas-heading">
        <div className="section-heading">
          <div><UserCheck size={19} /><h2 id="ai-user-quotas-heading">Per-User Token Usage &amp; Daily Limits</h2></div>
          <span>{data.users.length} users</span>
        </div>

        <div className="admin-processing-table">
          <div className="admin-processing-row admin-quota-row admin-table-head">
            <span>User</span>
            <span>Today Usage</span>
            <span>Remaining Today</span>
            <span>Month Usage</span>
            <span>Daily Token Limit</span>
          </div>
          {data.users.map((u) => (
            <div className="admin-processing-row admin-quota-row" key={u.user_id}>
              <div>
                <strong>{u.name || u.email}</strong>
                <small>{u.email} · {u.role}</small>
              </div>
              <span>Today: <strong>{u.today_tokens.toLocaleString()}</strong> tok ({u.today_requests} req)</span>
              <span>Remaining: <strong>{formatNumber(u.remaining_today_tokens)}</strong></span>
              <span>Month: <strong>{u.month_tokens.toLocaleString()}</strong> tok (${u.month_cost_usd.toFixed(4)})</span>
              <div className="admin-quota-input">
                <input
                  type="number"
                  min={0}
                  placeholder={`Default (${data.budgets.per_user_daily_token_quota || '∞'})`}
                  value={userLimits[u.user_id] ?? ''}
                  onChange={(e) => setUserLimits((prev) => ({ ...prev, [u.user_id]: e.target.value }))}
                  aria-label={`Daily token limit for ${u.email}`}
                />
                <button
                  className="button secondary"
                  type="button"
                  disabled={savingUserId === u.user_id}
                  onClick={() => void handleUserLimitSave(u.user_id)}
                >
                  Save
                </button>
                {u.daily_token_limit !== null && (
                  <button
                    className="button secondary"
                    type="button"
                    disabled={savingUserId === u.user_id}
                    onClick={() => void handleUserLimitSave(u.user_id, true)}
                  >
                    Default
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="admin-panel" aria-labelledby="ai-recent-runs-heading">
        <div className="section-heading">
          <div><Coins size={19} /><h2 id="ai-recent-runs-heading">Recent AI Runs &amp; Token Ledger</h2></div>
          <span>{data.recent_runs.length} recent</span>
        </div>
        {data.recent_runs.length ? (
          <div className="admin-processing-table">
            <div className="admin-processing-row admin-run-row admin-table-head">
              <span>Provider / Model</span>
              <span>Status</span>
              <span>Tokens (In / Out)</span>
              <span>Total</span>
              <span>Cost</span>
              <span>Latency / Note</span>
            </div>
            {data.recent_runs.map((run) => (
              <div className="admin-processing-row admin-run-row" key={run.id}>
                <div>
                  <strong>{run.provider} / {run.resolved_model || run.requested_model || 'default'}</strong>
                  <small>{run.task} · {new Date(run.started_at).toLocaleString()}</small>
                </div>
                <span className={`job-status-badge ${run.status === 'succeeded' ? 'completed' : run.status}`}>{run.status}</span>
                <span>{run.input_tokens} in / {run.output_tokens} out</span>
                <span><strong>{run.total_tokens}</strong> total</span>
                <span>${run.estimated_cost_usd.toFixed(5)}</span>
                <small>{run.latency_ms !== null ? `${run.latency_ms} ms` : '—'} {run.error_code ? `· ${run.error_code}` : ''}</small>
              </div>
            ))}
          </div>
        ) : (
          <div className="admin-empty">No AI runs recorded yet.</div>
        )}
      </section>
    </div>
  );
}
