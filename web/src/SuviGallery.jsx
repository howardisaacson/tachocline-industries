import { useEffect, useState } from "react";

// Seed set baked into the image. The daily ingest job overwrites
// /suvi/*.png and /suvi/metadata.json on the shared volume.
// https://services.swpc.noaa.gov/images/animations/suvi/primary/

const FRAMES = [
  { angstrom: 94, file: "094.png" },
  { angstrom: 131, file: "131.png" },
  { angstrom: 171, file: "171.png" },
  { angstrom: 195, file: "195.png" },
  { angstrom: 284, file: "284.png" },
  { angstrom: 304, file: "304.png" },
];

const SEED = {
  spacecraft: "GOES-19",
  start_utc: "2026-11-09T00:36:00Z",
  end_utc: "2026-11-09T00:40:00Z",
};

function formatUtc(iso) {
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(iso ?? "");
  if (!match) return iso;
  return `${match[1]} ${match[2]} UTC`;
}

/**
 * Six extreme-ultraviolet views of one four-minute window.
 * NOAA labels the channels in angstroms on the SUVI product page.
 */
export function SuviGallery() {
  const [meta, setMeta] = useState(SEED);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const response = await fetch("/suvi/metadata.json", { cache: "no-cache" });
        if (!response.ok) return;
        const body = await response.json();
        if (!cancelled && body?.start_utc && body?.end_utc) {
          setMeta(body);
        }
      } catch {
        // Keep the seed caption. The images are still the local files.
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, []);

  const startLabel = formatUtc(meta.start_utc);
  const endLabel = formatUtc(meta.end_utc);
  const cacheKey = encodeURIComponent(meta.start_utc ?? "");

  return (
    <section id="suvi" className="section">
      <h2>The Sun at six wavelengths</h2>
      <p className="section-copy">
        Six extreme-ultraviolet pictures from the {meta.spacecraft ?? "GOES"}{" "}
        Solar Ultraviolet Imager, all from the same four minutes. NOAA labels
        each channel in angstroms. Extreme ultraviolet is invisible, so these
        colors are NOAA's display of the composite, not a visible-light photo.
        This set starts at {startLabel} and ends at {endLabel}. The files are
        replaced once a day at 5am Pacific time. They are not the live
        animation.
      </p>
      <div className="suvi-grid">
        {FRAMES.map((frame) => (
          <figure key={frame.angstrom}>
            <img
              src={`/suvi/${frame.file}?t=${cacheKey}`}
              width={1280}
              height={1280}
              alt={`Sun at ${frame.angstrom} angstroms, ${meta.spacecraft ?? "GOES"} SUVI, ${startLabel}`}
            />
            <figcaption>{frame.angstrom} Å</figcaption>
          </figure>
        ))}
      </div>
      <p>
        <a
          className="interpretation-link"
          href="https://www.spaceweather.gov/products/goes-solar-ultraviolet-imager-suvi"
          rel="noopener noreferrer"
        >
          NOAA SWPC SUVI product page
        </a>
      </p>
    </section>
  );
}
