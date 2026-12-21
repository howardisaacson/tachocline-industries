import { Link } from "react-router-dom";

import powerGridsMarkdown from "../../docs/power-grids.md?raw";
import { MarkdownDoc } from "./MarkdownDoc.jsx";
import { SiteChrome } from "./SiteChrome.jsx";

const ABOUT_SLUG = "power-grids";

export function PowerGridsPage() {
  return (
    <SiteChrome aboutSlug={ABOUT_SLUG}>
      <main id="top" className="about-page">
        <section className="section about-doc" aria-label="Space weather and power grids">
          <p className="eyebrow">
            Explainer · <Link to={`/about/${ABOUT_SLUG}`}>About this page</Link>
            {" · "}
            Source: <code>docs/power-grids.md</code>
          </p>
          <MarkdownDoc markdown={powerGridsMarkdown} />
        </section>
      </main>
    </SiteChrome>
  );
}
