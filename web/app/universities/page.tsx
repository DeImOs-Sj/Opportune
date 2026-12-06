import type { Metadata } from "next";
import { data, countryName } from "@/lib/data";
import { formatDate } from "@/lib/dates";

export const metadata: Metadata = { title: "Universities" };

export default function Universities() {
  const byCountry = new Map<string, typeof data.universities>();
  for (const u of data.universities) byCountry.set(u.country, [...(byCountry.get(u.country) ?? []), u]);
  const order = [...byCountry.keys()].sort((a, b) => countryName(a).replace(/^\S+\s/, "").localeCompare(countryName(b).replace(/^\S+\s/, "")));

  return (
    <div className="page unis">
      <h1>Universities</h1>
      <p className="lede">
        {data.universities.length} universities in {order.length} countries, with the scholarships we track at each and
        application windows where the university publishes them.
      </p>
      {order.map((c) => (
        <section key={c}>
          <h2>{countryName(c)}</h2>
          <table className="table">
            <thead>
              <tr><th>University</th><th>City</th><th>Scholarships tracked</th><th>Application windows</th></tr>
            </thead>
            <tbody>
              {byCountry.get(c)!.map((u) => (
                <tr key={u.id}>
                  <td>
                    {u.website ? <a href={u.website} target="_blank" rel="noopener noreferrer">{u.name}</a> : u.name}
                    {u.notes ? <div className="note">{u.notes}</div> : null}
                  </td>
                  <td>{u.city ?? ""}</td>
                  <td className="num">{u.awards || ""}</td>
                  <td>
                    {u.intakes.length
                      ? u.intakes.map((i) => (
                          <div key={`${i.level}-${i.term}`}>
                            {i.term} ({i.level}): {i.deadline ? `closes ${formatDate(i.deadline)}` : `opens ${formatDate(i.opens!)}`}
                          </div>
                        ))
                      : <span className="note">Not published yet</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}
