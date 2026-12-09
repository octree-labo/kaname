import Link from "next/link";

const CARDS = [
  { href: "/partners", label: "取引先", desc: "共通マスタ・顧客管理" },
  { href: "/quotations", label: "見積", desc: "見積入力・承認・受注確定" },
  { href: "/orders", label: "受注", desc: "受注入力" },
  { href: "/purchase-orders", label: "発注", desc: "発注入力" },
  { href: "/purchases", label: "仕入", desc: "仕入入力" },
  { href: "/sales", label: "売上", desc: "売上入力" },
  { href: "/receipts", label: "入金", desc: "入金入力" },
  { href: "/payments", label: "支払", desc: "支払入力" },
  { href: "/inventory", label: "在庫・引当", desc: "在庫数・引当状況" },
];

export default function DashboardPage() {
  return (
    <div>
      <h1 className="text-xl font-semibold text-slate-900">ダッシュボード</h1>
      <p className="mt-1 text-sm text-slate-600">
        各業務モジュールへのショートカットです。
      </p>

      <div role="note" className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
        <p className="font-medium">このサイトはデモ環境です</p>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          <li>
            テナント管理（会社ごとにデータを分ける仕組み）は入っていません。すべての利用者が同じデータを見て、編集します。
          </li>
          <li>
            現在入っている取引先・商品・伝票などのサンプルデータは、すべて架空のものです。実在の会社・人物とは関係ありません。
          </li>
          <li>実在の取引先・商品・個人情報など、本物の業務データは入力しないでください。</li>
        </ul>
      </div>

      <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {CARDS.map((card) => (
          <Link
            key={card.href}
            href={card.href}
            className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm transition hover:border-slate-400"
          >
            <p className="font-medium text-slate-900">{card.label}</p>
            <p className="mt-1 text-sm text-slate-600">{card.desc}</p>
          </Link>
        ))}
      </div>
    </div>
  );
}
