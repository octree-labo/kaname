"use client";

import { useState } from "react";
import { useGuestGuard } from "@/lib/useGuestGuard";
import { GuestBlockedModal } from "@/components/GuestBlockedModal";
import { api, ApiError } from "@/lib/api";
import type { OrderImportOut, PartnerWithCurrentDetailOut, ProductOut } from "@/lib/types";

const WEEKDAYS = "日月火水木金土";

/** 「来週の火曜」を表す日付（受注日の翌週の火曜日） */
function nextWeekTuesday(base: string): Date {
  const d = new Date(`${base}T00:00:00`);
  const daysToNextMonday = ((8 - d.getDay()) % 7) || 7;
  d.setDate(d.getDate() + daysToNextMonday + 1);
  return d;
}

function pick<T>(list: T[]): T {
  return list[Math.floor(Math.random() * list.length)];
}

/** 会社名を、注文メールでよくある書き方（㈱・(株)）に崩す */
function casualCompanyName(name: string): string {
  return name.replace(/^株式会社\s*/, "㈱").replace(/\s*株式会社$/, "(株)").replace(/^有限会社\s*/, "(有)");
}

/** デモ用に、今のマスタにある得意先・商品を使った「それっぽい」注文メールを作る */
async function buildSampleText(orderDate: string): Promise<string> {
  const [partners, products] = await Promise.all([
    api.get<PartnerWithCurrentDetailOut[]>("/api/partners?partner_type=customer&page_size=20"),
    api.get<ProductOut[]>("/api/products?page_size=50"),
  ]);
  const customers = partners.filter((p) => p.currentDetail);
  if (customers.length === 0 || products.length < 2) {
    throw new Error("サンプルを作るための得意先・商品がマスタにありません");
  }
  const customer = pick(customers);
  const [p1, p2] = [...products].sort(() => Math.random() - 0.5);
  const due = nextWeekTuesday(orderDate);
  const contact = customer.currentDetail?.contactPerson ?? "購買担当";
  // 商品名は型番の前までにして、少し崩して書く（人が書く注文に近づける）
  const short = (name: string) => name.split(" ")[0];

  return [
    "お世話になっております。",
    `${casualCompanyName(customer.currentDetail!.name)}の${contact}です。`,
    "",
    "下記の通り注文いたします。",
    `・${short(p1.name)}（${p1.name.split(" ")[1] ?? ""}）　${Math.ceil(Math.random() * 9) + 1}${p1.unit}`,
    `・${p2.name}を${Math.ceil(Math.random() * 4) + 1}${p2.unit}`,
    "",
    `納期は来週の火曜（${due.getMonth() + 1}/${due.getDate()}）までにお願いできますでしょうか。`,
    "納品は午前中だと助かります。",
    "",
    "よろしくお願いいたします。",
  ].join("\n");
}

/**
 * 「注文文から取り込む」パネル（PLaMo）。
 * メール・FAXの文字起こし・電話メモを貼り付けると、受注伝票の下書きを作って入力欄に流し込む。
 * 登録はしない。人が確認してから「作成」を押す。
 */
export function AiOrderImport({
  orderDate,
  onImport,
}: {
  orderDate: string;
  onImport: (draft: OrderImportOut) => void;
}) {
  const { isGuest, blocked, setBlocked, guard } = useGuestGuard();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<OrderImportOut | null>(null);

  async function handleImport() {
    if (guard()) return;
    setError(null);
    setLoading(true);
    try {
      const draft = await api.post<OrderImportOut>("/api/orders/import-text", { text, orderDate });
      setResult(draft);
      onImport(draft);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "取り込みに失敗しました");
    } finally {
      setLoading(false);
    }
  }

  async function handleSample() {
    setError(null);
    try {
      setText(await buildSampleText(orderDate));
    } catch (err) {
      setError(err instanceof Error ? err.message : "サンプルを作れませんでした");
    }
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="rounded-md border border-violet-300 bg-violet-50 px-3 py-1.5 text-sm text-violet-800 hover:bg-violet-100"
      >
        ✨ 注文文から取り込む（AI）
      </button>
    );
  }

  return (
    <div className="rounded-md border border-violet-200 bg-violet-50 p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-medium text-violet-900">注文文から取り込む（PLaMo）</p>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-slate-600 hover:underline">
          閉じる
        </button>
      </div>
      <p className="mt-1 text-xs text-slate-700">
        取引先からのメール、FAXの文字起こし、電話のメモを貼り付けてください。得意先・商品・数量・単価を読み取って、下の入力欄に流し込みます。
        登録はしません。内容を確認してから「作成」を押してください。
      </p>
      <p className="mt-1 text-xs text-amber-800">
        入力した文章は、外部のAI（Preferred Networks の PLaMo）に送られます。デモでは架空の内容で試してください。
      </p>

      <label htmlFor="aiOrderText" className="sr-only">
        注文文
      </label>
      <textarea
        id="aiOrderText"
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={8}
        maxLength={4000}
        placeholder={"例）\nいつもお世話になっております。㈱○○の山田です。\n△△を10個、□□を2箱お願いします。\n納期は来週火曜までで。"}
        className="mt-2 w-full rounded-md border border-slate-300 bg-white p-2 text-sm"
      />

      <div className="mt-2 flex items-center justify-between gap-2">
        <button type="button" onClick={handleSample} className="text-xs text-violet-800 hover:underline">
          サンプルの注文文を入れる
        </button>
        <button
          type="button"
          onClick={handleImport}
          disabled={loading || (!isGuest && text.trim() === "")}
          className="rounded-md bg-violet-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-violet-600 disabled:opacity-50"
        >
          {loading ? "読み取り中…" : "読み取って入力欄に入れる"}
        </button>
      </div>

      {isGuest && (
        <p className="mt-2 text-xs text-slate-600">
          ゲストモードでは「読み取って入力欄に入れる」は使えません。ログインするとお試しいただけます。
        </p>
      )}
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <GuestBlockedModal
        open={blocked}
        onClose={() => setBlocked(false)}
        title="ゲストモードでは使えません"
        message="「読み取って入力欄に入れる」は外部のAI（PLaMo）を使うため、ログインした利用者だけがご利用いただけます。ログインしてからお試しください。"
      />

      {result && !loading && (
        <div className="mt-3 rounded-md border border-violet-200 bg-white p-3 text-xs text-slate-700">
          <p className="font-medium text-slate-900">読み取った内容</p>
          <dl className="mt-1 grid grid-cols-[6rem_1fr] gap-x-2 gap-y-1">
            <dt className="text-slate-500">得意先</dt>
            <dd>
              {result.partnerName ? `${result.partnerCode} ${result.partnerName}` : "（特定できず）"}
              {result.customerText && <span className="text-slate-500">　注文文: 「{result.customerText}」</span>}
            </dd>
            <dt className="text-slate-500">希望納期</dt>
            <dd>
              {result.deliveryDate
                ? `${result.deliveryDate}（${WEEKDAYS[new Date(`${result.deliveryDate}T00:00:00`).getDay()]}）`
                : "（なし）"}
              {result.deliveryText && <span className="text-slate-500">　注文文: 「{result.deliveryText}」</span>}
            </dd>
            <dt className="text-slate-500">連絡事項</dt>
            <dd>{result.remarks ?? "（なし）"}</dd>
            <dt className="text-slate-500">明細</dt>
            <dd>
              {result.lines.length} 行
              {result.lines.some((l) => l.needsReview) && (
                <span className="text-amber-700">（うち {result.lines.filter((l) => l.needsReview).length} 行は要確認）</span>
              )}
            </dd>
          </dl>
          <p className="mt-2 text-[11px] text-slate-500">
            受注伝票には納期・連絡事項の欄がないため、ここに表示するだけです。
          </p>
          {result.warnings.length > 0 && (
            <ul className="mt-2 list-disc pl-4 text-amber-800">
              {result.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
