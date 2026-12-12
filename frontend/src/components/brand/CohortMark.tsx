import * as React from 'react';
import { cn } from '@/lib/utils';

/**
 * The Cohort logo mark: seven equal circles (people) arranged on an arc that
 * forms a "C". Drawn in `currentColor`, so it takes the brand foreground
 * colour by default (#5B5FC7 light, #7F85F5 dark) or whatever text colour the
 * caller sets. Keep the geometry in sync with `public/favicon.svg` and
 * `public/cohort-mark.svg`.
 */
const COHORT_MARK_DOTS: ReadonlyArray<readonly [number, number]> = [
  [48.85, -58.22],
  [-4.42, -75.87],
  [-55.28, -52.15],
  [-76.0, 0.0],
  [-55.28, 52.15],
  [-4.42, 75.87],
  [48.85, 58.22],
];
const COHORT_MARK_DOT_RADIUS = 22;
const COHORT_MARK_VIEWBOX = '-113.5 -100 200 200';

interface CohortMarkProps extends React.SVGProps<SVGSVGElement> {
  /** Accessible name. Omit when the mark sits next to the visible word "Cohort". */
  title?: string;
}

export const CohortMark: React.FC<CohortMarkProps> = ({ title, className, ...props }) => (
  <svg
    viewBox={COHORT_MARK_VIEWBOX}
    fill="currentColor"
    role={title ? 'img' : undefined}
    aria-hidden={title ? undefined : true}
    focusable="false"
    className={cn('shrink-0 text-brand-foreground', className)}
    {...props}
  >
    {title && <title>{title}</title>}
    {COHORT_MARK_DOTS.map(([cx, cy]) => (
      <circle key={`${cx},${cy}`} cx={cx} cy={cy} r={COHORT_MARK_DOT_RADIUS} />
    ))}
  </svg>
);

export default CohortMark;
