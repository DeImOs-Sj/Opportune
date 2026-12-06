import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Details } from "@/components/details";
import { data, getScholarship } from "@/lib/data";
import { deadlineText, fundingClass, hostsText, levelsText } from "@/lib/format";

export function generateStaticParams() {
  return data.items.map((s) => ({ id: s.id }));
}

export async function generateMetadata({ params }: PageProps<"/s/[id]">): Promise<Metadata> {
  const s = getScholarship((await params).id);
  if (!s) return {};
  return {
    title: s.name,
    description: `${s.money}. ${hostsText(s, data.countries)}. Deadline: ${deadlineText(s)}.${s.seats ? ` Seats: ${s.seats.label}.` : ""}`,
  };
}

export default async function ScholarshipPage({ params }: PageProps<"/s/[id]">) {
  const s = getScholarship((await params).id);
  if (!s) notFound();
  const fc = fundingClass(s);
  return (
    <article className="page">
      <Link href="/" className="crumb">All scholarships</Link>
      <h1>{s.name}</h1>
      <p className="provider">{[s.provider, s.university?.name].filter((v, i, a) => v && a.indexOf(v) === i).join(", ")}</p>
      <dl className="headline-facts">
        <div><dt>Deadline</dt><dd>{deadlineText(s)}</dd></div>
        <div><dt>Funding</dt><dd className={`money ${fc}`}>{fc === "full" ? s.funding_label : s.money}</dd></div>
        <div><dt>Seats</dt><dd>{s.seats?.count ? `${s.seats.unofficial ? "~" : ""}${s.seats.count.toLocaleString("en")}` : s.seats ? "Varies" : "Not published"}</dd></div>
        <div><dt>Where</dt><dd>{hostsText(s, data.countries)}</dd></div>
        <div><dt>Level</dt><dd>{levelsText(s.levels)}</dd></div>
      </dl>
      <div className="detail">
        <Details s={s} countries={data.countries} showPageLink={false} />
      </div>
    </article>
  );
}
