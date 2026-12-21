// One GOES-19 SUVI composite, not the live animation.
// All six files use the same start and end in the NOAA filename:
// s20261109T003600Z_e20261109T004000Z. Checked 2026-11-09 against
// https://services.swpc.noaa.gov/images/animations/suvi/primary/

const FRAMES = [
  { angstrom: 94, src: "/suvi/094.png" },
  { angstrom: 131, src: "/suvi/131.png" },
  { angstrom: 171, src: "/suvi/171.png" },
  { angstrom: 195, src: "/suvi/195.png" },
  { angstrom: 284, src: "/suvi/284.png" },
  { angstrom: 304, src: "/suvi/304.png" },
];

/**
 * Six extreme-ultraviolet views of one four-minute window.
 * NOAA labels the channels in angstroms on the SUVI product page.
 */
export function SuviGallery() {
  return (
    <section id="suvi" className="section">
      <h2>The Sun at six wavelengths</h2>
      <p className="section-copy">
        Six extreme-ultraviolet pictures from the GOES-19 Solar Ultraviolet
        Imager, all from the same four minutes. NOAA labels each channel in
        angstroms. Extreme ultraviolet is invisible, so these colors are
        NOAA's display of the composite, not a visible-light photo. This set
        starts at 2026-11-09 00:36 UTC and ends at 00:40 UTC. It is one
        downloaded timestamp, not the live animation.
      </p>
      <div className="suvi-grid">
        {FRAMES.map((frame) => (
          <figure key={frame.angstrom}>
            <img
              src={frame.src}
              width={1280}
              height={1280}
              alt={`Sun at ${frame.angstrom} angstroms, GOES-19 SUVI, 2026-11-09 00:36 UTC`}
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
