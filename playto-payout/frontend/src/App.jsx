import { useState, useEffect, useCallback } from "react";
import axios from "axios";

const API = process.env.REACT_APP_API_URL || "http://localhost:8000/api/v1";

// ── Helpers ────────────────────────────────────────────────────────
function formatINR(paise) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
  }).format(paise / 100);
}

function timeAgo(dateStr) {
  const seconds = Math.floor((new Date() - new Date(dateStr)) / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return new Date(dateStr).toLocaleDateString("en-IN");
}

// ── Status badge ───────────────────────────────────────────────────
const STATUS_STYLES = {
  pending:    "bg-yellow-100 text-yellow-800 border border-yellow-200",
  processing: "bg-blue-100 text-blue-800 border border-blue-200",
  completed:  "bg-green-100 text-green-800 border border-green-200",
  failed:     "bg-red-100 text-red-800 border border-red-200",
};

function StatusBadge({ status }) {
  return (
    <span className={`text-xs font-semibold px-2.5 py-1 rounded-full capitalize ${STATUS_STYLES[status] || "bg-gray-100 text-gray-700"}`}>
      {status === "processing" ? "⏳ " : status === "completed" ? "✓ " : status === "failed" ? "✗ " : "● "}
      {status}
    </span>
  );
}

// ── Balance card ───────────────────────────────────────────────────
function BalanceCard({ label, amount, color, sub }) {
  return (
    <div className="bg-white rounded-2xl p-6 shadow-sm border border-gray-100">
      <p className="text-sm font-medium text-gray-500 mb-1">{label}</p>
      <p className={`text-3xl font-bold ${color}`}>{formatINR(amount)}</p>
      {sub && <p className="text-xs text-gray-400 mt-1">{sub}</p>}
    </div>
  );
}

// ── Payout form ────────────────────────────────────────────────────
function PayoutForm({ merchant, onSuccess }) {
  const [amount, setAmount]   = useState("");
  const [loading, setLoading] = useState(false);
  const [msg, setMsg]         = useState(null);

  const bankAccount = merchant.bank_accounts[0];

  async function submit() {
    const parsed = parseFloat(amount);
    if (!parsed || parsed <= 0) {
      setMsg({ type: "error", text: "Enter a valid amount" });
      return;
    }
    const paise = Math.round(parsed * 100);
    if (paise > merchant.available_balance_paise - merchant.held_balance_paise) {
      setMsg({ type: "error", text: "Amount exceeds available balance" });
      return;
    }

    setLoading(true);
    setMsg(null);
    try {
      await axios.post(
        `${API}/payouts/`,
        {
          merchant_id:     merchant.id,
          amount_paise:    paise,
          bank_account_id: bankAccount.id,
        },
        { headers: { "Idempotency-Key": crypto.randomUUID() } }
      );
      setMsg({ type: "success", text: `Payout of ${formatINR(paise)} requested!` });
      setAmount("");
      onSuccess();
    } catch (err) {
      const detail = err.response?.data?.error || "Request failed. Try again.";
      setMsg({ type: "error", text: detail });
    }
    setLoading(false);
  }

  return (
    <div className="bg-white rounded-2xl p-6 shadow-sm border border-gray-100">
      <h3 className="text-base font-semibold text-gray-800 mb-4">Request Payout</h3>
      <div className="flex gap-3">
        <div className="relative flex-1">
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400 font-medium">₹</span>
          <input
            type="number"
            placeholder="0.00"
            value={amount}
            onChange={e => setAmount(e.target.value)}
            onKeyDown={e => e.key === "Enter" && submit()}
            className="w-full border border-gray-200 rounded-xl pl-8 pr-4 py-3 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent text-gray-800"
          />
        </div>
        <button
          onClick={submit}
          disabled={loading}
          className="bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold px-6 py-3 rounded-xl transition-colors"
        >
          {loading ? "Sending…" : "Withdraw"}
        </button>
      </div>

      {bankAccount && (
        <p className="text-xs text-gray-400 mt-2">
          → {bankAccount.account_holder_name} &nbsp;·&nbsp; ••••{bankAccount.account_number.slice(-4)} &nbsp;·&nbsp; {bankAccount.ifsc_code}
        </p>
      )}

      {msg && (
        <p className={`mt-3 text-sm font-medium ${msg.type === "success" ? "text-green-600" : "text-red-600"}`}>
          {msg.text}
        </p>
      )}
    </div>
  );
}

// ── Payout history table ───────────────────────────────────────────
function PayoutTable({ merchantId }) {
  const [payouts, setPayouts] = useState([]);

  const load = useCallback(async () => {
    const { data } = await axios.get(`${API}/payouts/list/?merchant_id=${merchantId}`);
    setPayouts(data);
  }, [merchantId]);

  useEffect(() => {
    load();
    const iv = setInterval(load, 4000);
    return () => clearInterval(iv);
  }, [load]);

  if (!payouts.length) return (
    <div className="bg-white rounded-2xl p-6 shadow-sm border border-gray-100">
      <h3 className="text-base font-semibold text-gray-800 mb-2">Payout History</h3>
      <p className="text-sm text-gray-400">No payouts yet. Request one above!</p>
    </div>
  );

  return (
    <div className="bg-white rounded-2xl shadow-sm border border-gray-100 overflow-hidden">
      <div className="px-6 py-4 border-b border-gray-100">
        <h3 className="text-base font-semibold text-gray-800">Payout History</h3>
        <p className="text-xs text-gray-400 mt-0.5">Auto-refreshes every 4s</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50">
            <tr>
              {["ID", "Amount", "Status", "Attempts", "Created"].map(h => (
                <th key={h} className="text-left text-xs font-semibold text-gray-500 px-6 py-3 uppercase tracking-wider">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-50">
            {payouts.map(p => (
              <tr key={p.id} className="hover:bg-gray-50 transition-colors">
                <td className="px-6 py-4 font-mono text-gray-500 text-xs">#{p.id}</td>
                <td className="px-6 py-4 font-semibold text-gray-800">{formatINR(p.amount_paise)}</td>
                <td className="px-6 py-4"><StatusBadge status={p.status} /></td>
                <td className="px-6 py-4 text-gray-500">{p.attempt_count}</td>
                <td className="px-6 py-4 text-gray-400">{timeAgo(p.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── Ledger table ───────────────────────────────────────────────────
function LedgerTable({ entries }) {
  return (
    <div className="bg-white rounded-2xl shadow-sm border border-gray-100 overflow-hidden">
      <div className="px-6 py-4 border-b border-gray-100">
        <h3 className="text-base font-semibold text-gray-800">Ledger</h3>
        <p className="text-xs text-gray-400 mt-0.5">All credits and debits</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50">
            <tr>
              {["Date", "Description", "Type", "Amount"].map(h => (
                <th key={h} className="text-left text-xs font-semibold text-gray-500 px-6 py-3 uppercase tracking-wider">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-50">
            {entries.map(e => (
              <tr key={e.id} className="hover:bg-gray-50 transition-colors">
                <td className="px-6 py-4 text-gray-400 whitespace-nowrap">{timeAgo(e.created_at)}</td>
                <td className="px-6 py-4 text-gray-700 max-w-xs truncate">{e.description}</td>
                <td className="px-6 py-4">
                  <span className={`text-xs font-semibold px-2.5 py-1 rounded-full capitalize ${
                    e.entry_type === "credit"
                      ? "bg-green-100 text-green-700"
                      : "bg-red-100 text-red-700"
                  }`}>
                    {e.entry_type}
                  </span>
                </td>
                <td className={`px-6 py-4 font-mono font-semibold ${
                  e.entry_type === "credit" ? "text-green-600" : "text-red-600"
                }`}>
                  {e.entry_type === "credit" ? "+" : "−"}{formatINR(e.amount_paise)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── Main App ───────────────────────────────────────────────────────
export default function App() {
  const [merchants, setMerchants] = useState([]);
  const [selected, setSelected]   = useState(null);
  const [error, setError]         = useState(null);

  const fetchMerchants = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/merchants/`);
      setMerchants(data);
      if (!selected && data.length) setSelected(data[0].id);
    } catch {
      setError("Cannot reach backend. Make sure Django is running on port 8000.");
    }
  }, [selected]);

  useEffect(() => {
    fetchMerchants();
    const iv = setInterval(fetchMerchants, 5000);
    return () => clearInterval(iv);
  }, [fetchMerchants]);

  const merchant = merchants.find(m => m.id === selected);

  if (error) return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center">
      <div className="bg-red-50 border border-red-200 text-red-700 px-6 py-4 rounded-2xl max-w-md text-center">
        <p className="font-semibold mb-1">Connection Error</p>
        <p className="text-sm">{error}</p>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Nav */}
      <nav className="bg-white border-b border-gray-100 px-6 py-4">
        <div className="max-w-5xl mx-auto flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 bg-blue-600 rounded-lg flex items-center justify-center">
              <span className="text-white font-bold text-sm">P</span>
            </div>
            <div>
              <h1 className="text-base font-bold text-gray-900">Playto Pay</h1>
              <p className="text-xs text-gray-400">Payout Engine</p>
            </div>
          </div>
          <div className="flex gap-2">
            {merchants.map(m => (
              <button
                key={m.id}
                onClick={() => setSelected(m.id)}
                className={`px-4 py-2 rounded-xl text-sm font-medium transition-colors ${
                  selected === m.id
                    ? "bg-blue-600 text-white shadow-sm"
                    : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                }`}
              >
                {m.name}
              </button>
            ))}
          </div>
        </div>
      </nav>

      {/* Content */}
      <main className="max-w-5xl mx-auto px-6 py-8 space-y-6">
        {merchant ? (
          <>
            {/* Balance row */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <BalanceCard
                label="Available Balance"
                amount={merchant.available_balance_paise - merchant.held_balance_paise}
                color="text-green-600"
                sub="Ready to withdraw"
              />
              <BalanceCard
                label="Held Balance"
                amount={merchant.held_balance_paise}
                color="text-yellow-600"
                sub="Pending / processing payouts"
              />
              <BalanceCard
                label="Total Earned"
                amount={merchant.available_balance_paise}
                color="text-blue-600"
                sub="Gross ledger credits"
              />
            </div>

            <PayoutForm merchant={merchant} onSuccess={fetchMerchants} />

            <PayoutTable merchantId={merchant.id} />

            <LedgerTable entries={merchant.recent_entries} />
          </>
        ) : (
          <div className="flex justify-center py-20">
            <div className="w-6 h-6 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
          </div>
        )}
      </main>
    </div>
  );
}
