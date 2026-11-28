"""Per-domain visual-reasoning guidance, selected by storyboard domain tags.

Previously every scene received one ~5,200-token block covering every maths and
physics topic at once. Flash-Lite has ample context for that, so this is not a
capacity fix — it is an *instruction-dilution* fix: a calculus scene that also
reads magnetism, optics and astrophysics rules follows its own rules less
consistently and drifts toward generic diagrams.

Each module below is the concise, animation-relevant slice for one tag in
:data:`schemas.DOMAIN_TAGS`. Modules state visual opportunities and correctness
constraints; they never prescribe a fixed diagram or a scene template.

Every Manim construct referenced here was render-verified in this environment
(Manim CE 0.19.1, cairo, no LaTeX) before being written down — notably the
cobweb/staircase iteration diagram, ``Cross(Circle(...))`` for into-page field
symbols, ``Angle`` / ``RightAngle`` marks, and ``Polygon`` trapezia. The
``BarChart`` class is excluded on purpose: its ``__init__`` builds ``Tex``
labels and therefore requires a LaTeX binary that is not installed.
"""

from __future__ import annotations

import re
from typing import Iterable, List, Optional, Sequence

from p2l.core.schemas import (
    A_LEVEL_MATH_TOPICS,
    A_LEVEL_PHYSICS_TOPICS,
    DOMAIN_TAGS,
    MAX_TOTAL_DOMAIN_TAGS,
)

# --------------------------------------------------------------------------- #
# Correctness preamble — always sent with ANY specialist module (but not with a
# bare "general" scene, which has no domain claims to get wrong).
# --------------------------------------------------------------------------- #
_DOMAIN_HEADER = """DOMAIN VISUAL REASONING (guidance for THIS scene's subject — not a template.
Infer the right metaphor from the scene's objective; never force a listed
technique into a scene that does not need it):"""

_ACCURACY_RULE = """ACCURACY: every arrow, field line, particle, axis, rotation and trajectory must
represent a REAL relationship, never decoration. A metaphor must not imply a
false claim. If you cannot say what a mark means, do not draw it."""


_SUBJECT_VISUAL_PLANNING = """MATHS AND PHYSICS VISUAL PLANNING (apply only when relevant):
- Engagement — create a CURIOSITY GAP with a concrete unfinished pattern,
  surprising observation, or physical outcome. Invite a prediction before the
  explanation, let visible evidence resolve it, and return to the opening visual
  at the payoff so the learner can feel what changed in their understanding.
- Maths — build a REPRESENTATION BRIDGE: keep a diagram, axes, or number line
  stable; vary one quantity at a time; show what stays invariant and expose
  domain restrictions. Color-link algebraic terms to geometric, graphical, or
  numerical evidence instead of presenting a formula dump.
- Physics — establish the system boundary, reference frame, positive direction,
  and assumptions before motion. Animate CAUSE -> MECHANISM -> OBSERVABLE EFFECT;
  attach vectors to the body they act on and synchronize the apparatus with a
  graph, measured readout, units, or before/after conservation ledger."""


_MATH_DOMAIN_TAGS = frozenset({
    "algebra", "geometry", "linear_algebra", "calculus",
    "probability_statistics",
})
_PHYSICS_DOMAIN_TAGS = frozenset({
    "mechanics", "waves", "electricity", "magnetism", "optics", "thermal",
    "quantum_nuclear", "astrophysics",
})

_MATH_VISUAL_ARGUMENT = """MATHS VISUAL ARGUMENT:
- Stage the central discovery as PREDICT -> VARY -> NOTICE -> NAME. Do not reveal
  the final symbolic statement until the changing construction has made its
  pattern visible; simplify the frame at the insight, then hold it briefly.
- Keep one stable representation frame and vary one quantity at a time; make the
  invariant visible. Preserve axes, scale, orientation, and object identity.
- Give every symbol a visible referent. Use stable semantic color to connect the
  same quantity across the diagram, graph, table, and notation; show domain
  restrictions, excluded values, and limiting cases where they matter.
- Let evidence produce notation: transform or copy from the visual into a
  `math_label`, then resolve as observed pattern -> symbolic statement ->
  interpretation. Do not replace the argument with a formula card."""

_COMPACT_MATH_VISUAL_ARGUMENT = (
    "MATHS VISUAL ARGUMENT: visible evidence -> notation."
)

_PHYSICS_VISUAL_ARGUMENT = """PHYSICS CAUSE-AND-MEASUREMENT:
- Stage the discovery as PREDICT -> INTERVENE -> MEASURE -> EXPLAIN. Establish
  the initial state and invite an outcome prediction, then make one controlled
  change so the measured response changes in lockstep with the apparatus before
  revealing the governing relation.
- Establish the system boundary, reference frame, positive direction, and stated
  assumptions before motion. Then animate CAUSE -> MECHANISM -> OBSERVABLE EFFECT.
- Anchor every vector to the correct body and keep direction and relative length
  meaningful. Couple the physical change to a synchronized graph or numeric_readout
  with units; time markers and colors must agree.
- Make comparisons measurable. Preserve totals in a before/after conservation
  ledger, and label any deliberately exaggerated geometry `not to scale` rather
  than implying false precision."""

_COMPACT_PHYSICS_VISUAL_ARGUMENT = """PHYSICS CAUSE-AND-MEASUREMENT: establish system/frame; show cause ->
mechanism -> observable effect; anchor vectors to the correct body; sync units,
graph/readout, and conserved totals; mark exaggeration `not to scale`."""


def build_subject_visual_planning_guidance() -> str:
    """Shared pre-render direction for scripts and storyboards."""
    return _SUBJECT_VISUAL_PLANNING


def _subject_execution_contract(primary: str, compact: bool = False) -> str:
    """Return only the primary subject family's scene-level visual grammar."""
    if primary in _MATH_DOMAIN_TAGS:
        return (
            _COMPACT_MATH_VISUAL_ARGUMENT if compact else _MATH_VISUAL_ARGUMENT
        )
    if primary in _PHYSICS_DOMAIN_TAGS:
        return (
            _COMPACT_PHYSICS_VISUAL_ARGUMENT
            if compact
            else _PHYSICS_VISUAL_ARGUMENT
        )
    return ""


# Topic-level guidance is deliberately separate from the controlled domain
# taxonomy.  A valve lesson is still mechanics (and sometimes geometry), but
# it needs a concrete apparatus contract that would be noise in an unrelated
# mechanics scene.  Keep detection conservative so a generic "flow" sentence
# does not opt into the overlay by accident.
_TUBE_FITTING_TOPIC_RE = re.compile(
    r"(?:\b(?:tube|tubing)\s+(?:compression\s+)?fittings?\b)|"
    r"(?:\b(?:two|double)[-\s]+ferrule\b)|"
    r"(?:\bcompression\s+fittings?\b.*\b(?:tube|tubing|ferrules?)\b)|"
    r"(?:\bfront\s+ferrule\b.*\brear\s+ferrule\b)",
    re.IGNORECASE | re.DOTALL,
)


# Safety/content sources for this prompt contract:
# - Manufacturer procedure and cautions:
#   https://www.swagelok.com/downloads/WebCatalogs/en/MS-12-01.PDF
# - Example service-specific post-assembly leak-test requirement:
#   https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.110
_TUBE_FITTING_GUIDANCE = """TUBE-FITTING INSTALLATION VISUAL CONTRACT (apply only to this topic)
- Treat the manufacturer's approved instructions, the fitting's current product
  data, and the applicable site/regulatory procedure as the source of truth.
  If manufacturer, size, material, service, pressure, or region is missing, stay
  qualitative. Explicitly do not invent torque, turn count, pressure rating,
  thread standard, lubricant, gauge criterion, or acceptance value.
- Begin with a safety boundary: identify the fitting and compatible components,
  isolate and depressurize the system where applicable, use required PPE, and
  verify that work is permitted by the approved procedure. Never depict work on
  a live pressurized connection; do not mix or interchange parts from different
  manufacturers.
- Build one persistent assembly with stable identities: tube, fitting body, nut,
  front ferrule, rear ferrule, tube stop/shoulder, and threaded region. Use an
  exploded 3D assembly first, then transform those same components into the
  assembled state; never substitute unrelated shapes between steps.
- Show the preparation and installation evidence in order: select compatible
  tubing; make a clean square-cut end; deburr and clean it; inspect for damage;
  orient the nut and ferrules correctly; push the tube until it is fully inserted
  against the internal stop; bring the nut to finger-tight; hold the body steady;
  then apply only the supplied manufacturer's pull-up procedure.
- Use a translucent cutaway for the teaching moment: use translucent enclosing geometry
  only for the body or nut while the tube, ferrules, stop, and contact
  regions remain opaque and high-contrast. This is an instructional cutaway, not
  a radiographic simulation. Label and distinguish front and rear ferrules.
- For bounded helical thread cues, use a few static `ParametricFunction` helixes
  and profile lines rather than a dense reactive mesh. Without verified pitch,
  diameter, profile, handedness, and engagement dimensions, call the threads
  representative and never imply inspection-grade CAD or metrology accuracy.
- Make internal cause and effect visible: external nut travel leads to rear-ferrule
  drive, front-ferrule seating, and tube grip/seal contact. Do not animate ferrules
  passing through solids, reversing order, or biting before the tube is fully
  inserted. Do not claim universal deformation or sealing behaviour beyond the
  supplied manufacturer documentation.
- Finish with inspection and verification: use only the manufacturer-approved
  gauge/mark/torque criterion for that exact fitting and installation state.
  Require the applicable post-assembly leak test and documentation before service;
  never use a flame for leak testing. Do not reuse an initial-assembly gauge rule
  for reassembly unless the manufacturer explicitly permits it.
- For storyboard routing, use mechanics as the primary domain and geometry as a
  secondary domain when the exploded assembly, thread helix, or seating section is
  drawn. Choose dimension=\"3d\" only for scenes where depth reveals component order,
  thread engagement, or internal seating; use settled 2D sections for checklists.
- Prefer cumulative continuity across the installation: preserve component identity,
  the same fitting, camera axis, and component colours from inspection through final
  verification. Each scene should change one installation state and settle on the
  evidence the learner must verify before proceeding."""


_VALVE_TOPIC_RE = re.compile(
    r"(?:\b(?:valve|ball\s+valve|gate\s+valve|butterfly\s+valve|check\s+valve|"
    r"control\s+valve|orifice|nozzle|hydraulic|pneumatic)\b)|"
    r"(?:\bpipe\w*\b.*\b(?:fluid|flow|pressure)\b)|"
    r"(?:\b(?:fluid|flow|pressure)\b.*\bpipe\w*\b)",
    re.IGNORECASE | re.DOTALL,
)


_VALVE_FLUID_GUIDANCE = """VALVE / FLUID-SYSTEM VISUAL CONTRACT (apply only to this topic)
- Treat the lesson as one persistent 2D cross-section by default: inlet is on
  the left, outlet on the right, and the pipe axis stays fixed across related
  scenes. Keep the pipe walls, valve body, ball/bore, and fluid as distinct
  objects with stable colours and identities.
- Establish the reference flow direction and the idealisation before changing
  the control state. Use a small bounded set of arrows or streamlines to show
  direction and relative spacing; this is a schematic, not a CFD simulation.
- For a ball valve, rotate the rigid ball-and-bore assembly about one fixed
  centre. Open means the bore aligns with the pipe; partial opening means the
  projected passage visibly narrows; closed means the unbored solid face blocks
  the path. Never rotate only a handle, draw a bore through the wrong axis, or
  recreate the whole apparatus for each state.
- Make the cause/effect chain visible in order: control angle -> effective
  opening -> through-valve flow/average velocity. Preserve upstream and
  downstream sides so the learner can see what changed. A 45-degree state is a
  qualitative restriction unless a supplied model derives a numeric coefficient.
- If Q = A * v is used, map A to the visible opening, v to the average
  through-valve velocity, and Q to volumetric flow rate. In the ideal closed
  state show Q -> 0 because the passage is blocked; do not imply that every
  upstream fluid particle instantly has zero speed or that a line density alone
  proves acceleration.
- For storyboard routing, use mechanics as the primary domain for the physical
  apparatus and add algebra only on beats that actually draw or transform the
  equation. Geometry is secondary only when the rotation, projection, or opening
  measurement is itself the evidence.
- For one valve mechanism unfolding over several scenes, prefer cumulative
  continuity: carry the same pipe, ball, bore, and flow path forward, changing
  one control state at a time. Do not satisfy visual variety by switching to
  unrelated cards or isolated diagrams.
- Pace each valve scene as three visible beats: establish the current state,
  change the angle or opening, then show the flow consequence and a resolved
  comparison. Keep the flow or the changing assembly moving during narration;
  never spend the final half of the scene on an empty hold.
- Prefer solid geometry, outlined chambers, short directional arrows, one
  highlighted opening measurement, and a matched before/after transform. Avoid
  fake 3D, decorative gauges, title cards, or dense particle fields. Use Rotate,
  Transform, MoveAlongPath, or bounded geometry changes; never raw add_updater,
  unbounded particle simulation, or per-frame text reconstruction."""


def is_valve_or_fluid_topic(value: Optional[str]) -> bool:
    """Return whether text clearly describes a valve/fluid apparatus lesson."""
    if not isinstance(value, str):
        return False
    return bool(_VALVE_TOPIC_RE.search(value))


def is_tube_fitting_topic(value: Optional[str]) -> bool:
    """Return whether text clearly requests tube-fitting installation guidance."""
    if not isinstance(value, str):
        return False
    return bool(_TUBE_FITTING_TOPIC_RE.search(value))


def tube_fitting_requires_true_3d(value: Optional[str]) -> bool:
    """Return whether depth is evidence for a tube-fitting mechanism scene."""
    if not is_tube_fitting_topic(value):
        return False
    text = str(value).lower()
    return any(
        token in text
        for token in (
            "exploded",
            "internal",
            "cutaway",
            "x-ray",
            "x ray",
            "thread engagement",
            "visible threads",
            "ferrule seating",
            "component order",
        )
    )


def build_topic_visual_guidance(value: Optional[str]) -> str:
    """Return a narrowly scoped apparatus contract, or an empty string.

    The public subject taxonomy remains unchanged: this is an internal prompt
    overlay selected from the actual topic/scene text, not a new schema enum.
    """
    if is_tube_fitting_topic(value):
        return _TUBE_FITTING_GUIDANCE
    if is_valve_or_fluid_topic(value):
        return _VALVE_FLUID_GUIDANCE
    return ""


# --------------------------------------------------------------------------- #
# MATHEMATICS modules
# --------------------------------------------------------------------------- #

_ALGEBRA = """ALGEBRA, FUNCTIONS & SEQUENCES
- Derivations: keep aligned expressions with a STABLE colour per term and
  TransformFromCopy one line into the next, so a term visibly becomes its
  successor. Never cut to a disconnected new text slide.
- Graph transformations: Transform one axes.plot(f) directly into axes.plot(g)
  so the curve visibly SLIDES, STRETCHES or FLIPS — the clearest way to show
  f(x)+a, f(x-a), a*f(x), -f(x), f(-x).
- Exponentials & logarithms: plot growth/decay and mark equal-width steps along
  x with get_vertical_line so the constant doubling/halving ratio is VISIBLE
  rather than asserted; a half-life or doubling time is one such interval. A
  logarithm is the inverse — reflect the exponential in the line y=x. For
  log-linearisation, Transform the curved plot into a straight Line on
  relabelled axes; the straightening IS the insight.
- Asymptotes: draw them as thin DashedLine objects BEFORE the curve, then
  Create the curve approaching without touching. Mark excluded points with a
  hollow Dot (a small Circle, no fill); show domain/range as highlighted
  intervals along the axes.
- Sequences & series: terms as a row of dots/bars arriving one at a time
  (LaggedStart) — spreading for a divergent sequence, settling toward a fixed
  value for a convergent one. A partial sum as a growing bar or a staircase of
  stacked rectangles. A recurrence must build each term FROM the previous one
  (TransformFromCopy), never independently."""


_LINEAR_ALGEBRA = """VECTORS & LINEAR ALGEBRA
- Position vectors as arrows FROM the origin TO a point; addition as tip-to-tail
  placement (GrowArrow the second arrow starting where the first ends); scalar
  multiplication as stretching along the same line.
- Matrix Transformations — THE COLUMN BASIS RULE (3Blue1Brown signature visual):
  A matrix [[a, b], [c, d]] is NOT a box of 4 numbers — it is a instruction for
  where space goes:
  - Column 1 [a, c]^T is WHERE i_hat (1,0) LANDS. Draw i_hat as a thick GREEN arrow.
  - Column 2 [b, d]^T is WHERE j_hat (0,1) LANDS. Draw j_hat as a thick RED arrow.
  - Use NumberPlane for the background grid. Transform i_hat -> [a,c], j_hat -> [b,d],
    and the NumberPlane simultaneously using play(i_hat.animate.move_to(...),
    j_hat.animate.move_to(...), plane.animate.apply_matrix([[a,b],[c,d]])).
- Clean Matrix Notation (No-LaTeX Bracket Pattern):
  Never write messy text strings like "[[2,1],[1,3]]". Render matrices by placing
  4 distinct plain Text entries inside a 2x2 grid, flanked by left and right
  bracket lines (or bracket Arc/Line pairs forming [ ]). Ensure generous spacing
  (buff=0.35) so numbers never touch or overlap bracket borders.
- CRAMER'S RULE (only when the lesson is about solving a 2x2 linear system):
  Teach one connected argument, not a sequence of disconnected determinant cards.
  Start with the two equations and visibly regroup them into the coefficient
  matrix A, unknown vector x, and constant vector b in A x = b. Keep A, x, and b
  on screen as named, stable objects while the explanation proceeds. Build D, Dx,
  and Dy from the SAME matrix: keep the coefficient matrix visible, then replace
  one column at a time with b and highlight only the changed column. Use the
  lightweight matrix/fraction primitives or explicit Text-and-Line geometry; do
  not use unsupported Bracket, Parentheses, MathTex, Tex, or TransformMatchingTex.
  Pair the algebra with a NumberPlane showing both equation lines. Reveal the same
  intersection point as the geometric solution and connect it to x = Dx/D and
  y = Dy/D. For det(A) = 0, animate the lines becoming parallel or coincident and
  state visually that there is no unique intersection; do not imply division by
  zero gives a valid solution. Use colour roles consistently: A/determinant in
  one colour, b/replaced column in a second, and the solution/intersection in a
  third. Prefer a readable 2D composition with deliberate transforms and short
  holds over decorative depth or repeated re-created matrices.
- Determinant as Area & Orientation:
  - The determinant det(A) = ad - bc is the SIGNED AREA of the unit square after transformation.
  - Draw the unit square (Polygon between (0,0), i_hat, i_hat+j_hat, j_hat) before
    transformation, then Transform it into the transformed parallelogram.
  - Shade the transformed parallelogram with get_area or a semi-transparent Polygon.
  - If det(A) < 0, highlight that space was FLIPPED (orientation inversion / chirality change).
  - If det(A) = 0, show the 2D plane collapsing into a 1D line (rank 1) or 0D point (rank 0).
- Eigenvectors & Eigenvalues:
  - An eigenvector is a line where vectors DO NOT ROTATE during transformation — they only stretch by factor lambda.
  - Draw the eigenvector as a long dashed line. Place a vector arrow on it and show it stretching by lambda while off-axis vectors rotate off their lines.
- Matrix Multiplication (Composition):
  - AB means apply A FIRST, then apply B to the result. Show two sequential grid warps."""

_CALCULUS = """CALCULUS
- Plot on Axes; roots as x-intercept Dots, intersections where two plots meet.
- A derivative as a tangent's changing slope. Two good options: (discrete)
  Create a wide secant with get_secant_slope_group(x, graph, dx=1.0, ...) then
  Transform it into a narrow one (dx=0.01) — the gradient settling onto the
  tangent, best for a single before/after; or (continuous) THE TANGENT SWEEP —
  one ValueTracker on x driving an always_redraw tangent Line that slides along
  the curve so the slope visibly changes at every point, best when "how the
  gradient varies along the curve" is the point (this is the verified
  CONTROLLED CONTINUOUS MOTION tangent pattern — obey its render-cost limits).
- Product Rule (uv)' = u'v + uv' (Visual Area Expansion):
  Visualize u * v as a Rectangle of width u and height v. As u and v change,
  show the area expanding by adding a vertical strip (u * dv) and a horizontal
  strip (v * du), with the tiny corner (du * dv) shrinking to 0 as dx -> 0.
- Chain Rule dy/dx = (dy/du) * (du/dx):
  Visualize as two linked rate sliders or gear wheels: input x drives intermediate u
  at rate du/dx, which drives output y at rate dy/du. The overall rate is the product.
- Fundamental Theorem of Calculus (Area Accumulator):
  - Let A(x) = integral from a to x of f(t) dt (shaded get_area from a to x).
  - Move x right by a small step dx using ValueTracker. Show a thin vertical strip of
    width dx and height f(x) being added to the area: dA = f(x) * dx.
  - Therefore dA/dx = f(x) — the rate of area accumulation IS the height of the curve!
- Second Derivative f''(x), Concavity & Inflection Points:
  - Concave Up (f'' > 0): Tangent line sits BELOW the curve; gradient f' is INCREASING.
  - Concave Down (f'' < 0): Tangent line sits ABOVE the curve; gradient f' is DECREASING.
  - Point of Inflection: The point where f''(x) = 0 and concavity reverses (tangent crosses through the curve).
- Differential Equations & Slope Fields:
  - Draw a Slope Field (a grid of short Line segments whose slopes match dy/dx = f(x,y)).
  - Animate a Dot tracing a solution curve through the slope field, aligning with the tangent lines at every point.
- Stationary points: a SHORT HORIZONTAL tangent Line at each one — horizontality
  is the visual definition of gradient zero. Distinguish a maximum from a
  minimum by sliding a tangent through the point so its slope visibly changes
  sign; at an inflection the curve's bend reverses while the tangent's sign
  holds. Plotting f'(x) on aligned Axes beneath f(x) makes the stationary
  points of f line up with the roots of f'.
- Integration as get_area filling under a curve; a Riemann sum refining via
  get_riemann_rectangles with smaller dx (Transform coarse -> fine).
- Trapezium rule: build trapezia from Polygon(axes.c2p(x0,0),
  axes.c2p(x0,f(x0)), axes.c2p(x1,f(x1)), axes.c2p(x1,0)) via LaggedStart, then
  Transform a few wide ones into many narrow ones so the shrinking error against
  the true get_area is visible.
- Iteration / root-finding: the standard visual is a cobweb/staircase — plot
  y=g(x) and the line y=x on the same Axes, then a zig-zag of alternating
  vertical and horizontal Lines bouncing between them (LaggedStart) converging
  on (or escaping from) the root. For a sign-change argument, show the curve
  crossing the x-axis between two marked points.
- Volume of revolution is one of the few genuinely 3D-worthy maths topics: a
  Surface built from the function, or one representative disc whose radius is
  f(x). If the region plus a single rotating cross-section conveys it, PREFER
  the 2D version.
- Parametric motion via plot_parametric_curve + a Dot on MoveAlongPath."""

_PROBABILITY_STATISTICS = """PROBABILITY & STATISTICS
- Probability as a tree, a partitioned sample-space rectangle, or proportional
  bars — a structure the viewer can count, not a stated number.
- A distribution as a plotted curve with a shaded region (get_area). Show a
  BINOMIAL (discrete) as separated Rectangles with gaps and a NORMAL
  (continuous) as a smooth curve; never blur that distinction.
- Hypothesis testing: the critical region is a shaded TAIL (get_area over the
  tail x_range in a warning colour, the rest neutral), with the test statistic
  dropped in as a Dot or vertical Line so the viewer sees at once whether it
  lands inside. A two-tailed test shades BOTH ends with half the area each.
- Standard deviations as marked equal intervals either side of the mean, with
  nested shaded areas.
- A histogram or bar chart is a row of scaled Rectangles (height ~ frequency,
  built with LaggedStart) — do NOT use the BarChart class: it renders its
  labels with Tex and LaTeX is not installed here, so it will fail.
- A box plot as a Line (whiskers) with a Rectangle (the box) in correct
  proportion; correlation as a scatter of Dots with a Line fitted through."""


_MECHANICS = """MECHANICS (kinematics, forces, energy, momentum, circular motion, SHM)
- Kinematics: a Dot at successive positions with EVEN spacing for constant
  velocity and WIDENING spacing for acceleration — the spacing carries the
  physics. Velocity as an arrow whose length tracks speed. The signature
  visual is GRAPH CORRESPONDENCE: displacement-time above velocity-time, the
  gradient of the first matching the height of the second (a tangent Line and a
  get_vertical_line moving together), and AREA under v-t as displacement
  (get_area). Projectiles: a constant horizontal component and an accelerating
  vertical one, tracing the parabola with plot_parametric_curve + MoveAlongPath.
- Forces: free-body arrows FROM the body, lengths proportional to magnitude (a
  bigger force MUST look longer). Resolve into components with DashedLine parts
  and a RightAngle mark; equilibrium as arrows closing tip-to-tail into a
  polygon; an inclined plane with weight resolved along and normal to the
  slope. Newton's third-law pairs act on DIFFERENT bodies — drawing both on one
  body is a physics error.
- Moments: a beam on a pivot with each force's PERPENDICULAR distance drawn as
  a DashedLine to its line of action; balance is the two turning effects
  visibly matching, and a longer distance must LOOK longer. Connected particles
  over a pulley share ONE tension magnitude and ONE acceleration magnitude —
  that shared value is the whole modelling assumption. Friction opposes the
  direction of (attempted) motion, along the surface. Hooke's law as extension
  proportional to load, with a force-extension plot that is straight while
  elastic and then bends.
- Energy: a bar per store (kinetic, gravitational, elastic, thermal) where the
  TOTAL height stays constant while energy moves between bars, paired with the
  physical object so the viewer sees which configuration matches which split.
  Work done as get_area under a force-displacement graph.
- Momentum: before/after panels with velocity arrows proportional to speed and
  masses as differently-sized shapes; the summed momentum arrow must be
  IDENTICAL before and after — that identity is the point. Elastic vs inelastic
  shows in whether the kinetic-energy bars still match.
- Circular motion: MoveAlongPath around a Circle with the centripetal arrow
  ALWAYS to the centre and velocity ALWAYS tangential (draw the radius and mark
  the RightAngle). Never draw an outward "centrifugal" force in an inertial
  frame. Removing the force sends the object along the tangent.
- SHM: acceleration points BACK toward equilibrium and grows with displacement
  — a restoring-force arrow that flips side to side and is longest at maximum
  displacement. The strongest visual is COUPLED CONTINUOUS MOTION: one
  ValueTracker (phase or time) drives BOTH the oscillator's position AND the
  point on the displacement-time sine beside it, so the mass and the graph move
  in genuine lockstep and the curve is generated by the motion (the verified
  CONTROLLED CONTINUOUS MOTION mechanism-with-coupled-effect pattern; keep it
  ~3s and let geometry, not per-frame Text, carry any value). A discrete Dot
  tracing an already-drawn sine is an acceptable fallback when reliability
  matters more. KE and PE bars swap while their sum holds. Damping as a
  decreasing-amplitude envelope."""

_WAVES = """WAVES
- A plotted sine where amplitude, wavelength, frequency and phase are
  measurable, LABELLED distances — a double-headed arrow spanning one
  wavelength beats the word "wavelength".
- A travelling wave should actually TRAVEL: one ValueTracker on phase driving an
  always_redraw sine so the waveform propagates continuously, rather than jumping
  between static frames (the verified CONTROLLED CONTINUOUS MOTION wave-phase
  pattern — keep it ~3s, one reactive plot). Superposition as two waves
  Transforming into their sum, or (stronger) two phase-driven waves plus their
  live sum so the reinforcement/cancellation is watched as the phases slide; a
  standing wave as fixed nodes with antinodes growing between them.
- Reflection, refraction, diffraction and interference as staged geometric
  constructions with correct angles and path differences.
- Distinguish transverse from longitudinal explicitly: longitudinal is a row of
  Dots bunching into compressions and spreading into rarefactions, NOT a
  transverse sine wave."""

_ELECTRICITY = """ELECTRICITY & CIRCUITS
- Current as charge carriers (Dots) drifting along a conductor at a rate that
  visibly matches the current; potential difference as an energy drop across a
  component; resistance as an impediment that slows the carriers.
- I-V characteristics on Axes: straight for an ohmic conductor, curved for a
  filament lamp or diode — the SHAPE is the physics.
- Circuits as clean node-and-edge diagrams from straight Lines with
  right-angled corners and labelled components; show the path with animated
  Dots or ShowPassingFlash along the wires. Series: the SAME current
  everywhere, p.d.s adding. Parallel: the SAME p.d. across branches, current
  splitting — animate the split at the junction. Show a change (a switch
  closing, a resistor added) by re-animating the flow, not by relabelling.
- Capacitors: charge accumulating on two plates while the charging current
  DECREASES, with the exponential charge/discharge curve on Axes and the time
  constant marked as a specific interval; stored energy as get_area under a
  charge-voltage plot.
- Electric fields: radial lines OUT of positive and INTO negative charge, with
  arrowheads and correct symmetry; a uniform field between parallel plates as
  evenly spaced parallel arrows. Field lines never cross and never start or end
  in empty space. A test charge's force is tangent to a field line;
  equipotentials run perpendicular to the field lines."""

_MAGNETISM = """MAGNETISM & ELECTROMAGNETIC INDUCTION
- Use the standard page convention: OUT of the page is a Circle with a Dot at
  its centre; INTO the page is a Circle with Cross(Circle(...)) through it.
- The field around a straight current-carrying wire is concentric Circles with
  the correct sense; a bar magnet's field loops from N to S.
- The motor effect involves three mutually perpendicular directions (current,
  field, force) — draw them with explicit RightAngle marks and get the
  handedness right; a reversed force is a physics error.
- Induction is driven by CHANGING flux, so the animation must show something
  changing — a magnet entering a coil, an area shrinking, a field
  strengthening. The induced current appears only WHILE the change happens and
  stops when it stops. Lenz's law means the induced effect visibly OPPOSES the
  change that caused it; do not imply the effect precedes or causes its own
  driver."""

_OPTICS = """OPTICS
- Ray diagrams with straight rays and correct angles measured from the NORMAL —
  draw the normal as a DashedLine and mark the angles with Angle.
- Refraction bends toward the normal entering a denser medium; total internal
  reflection occurs only past the critical angle and only going into a less
  dense medium.
- Lens and mirror images built from the standard principal rays, with the image
  located where the rays actually meet (or appear to)."""

_THERMAL = """THERMAL PHYSICS
- Particles as Dots whose speed and spacing represent temperature and state;
  heating as faster motion.
- A change of state is a change in ordering/spacing at CONSTANT temperature —
  pair it with a temperature-time graph showing the flat plateau, because the
  plateau is the insight.
- Gas laws as a pressure-volume plot on Axes with a piston Rectangle changing
  size alongside, so the graph and the apparatus move together.
- Energy transfer as a directional flow between labelled regions."""

_QUANTUM_NUCLEAR = """QUANTUM, PARTICLE & NUCLEAR PHYSICS
- A photon is a DISCRETE packet (a small marked object or short wavy Line),
  never a continuous stream — the quantisation is the point. Atomic energy
  levels as UNEQUALLY spaced horizontal Lines with an electron Dot jumping
  between them, emitting or absorbing a photon whose colour matches the gap;
  the line spectrum is thin coloured Rectangles at positions set by those gaps.
- Photoelectric effect: electrons are released only ABOVE a threshold
  frequency — show a below-threshold photon producing nothing however many
  arrive, since that failure is the evidence.
- Standard model structure as a grouped grid of labelled Dots/Circles with
  colour marking the family; a hadron as its quarks inside a containing shape
  (three for a baryon, a quark-antiquark pair for a meson).
- Interactions as a Feynman-style diagram: straight Lines meeting at a vertex
  Dot, a distinctly styled (wavy/dashed) exchange boson between vertices, and
  time running consistently in ONE direction. Tally charge, baryon and lepton
  number on each side to show conservation.
- Nuclei as clustered Dots in two colours. Alpha decay as a two-proton
  two-neutron cluster leaving; beta-minus as a neutron becoming a proton with
  an electron emitted; gamma as an energy-level drop.
- Radioactive decay as an exponential curve with successive half-lives marked
  as EQUAL x intervals each halving y (get_vertical_line at each) — the equal
  spacing IS the concept. Binding energy per nucleon as the curve peaking near
  iron, with fission on the heavy side and fusion on the light side both moving
  TOWARD the peak."""

_ASTROPHYSICS = """ASTROPHYSICS & GRAVITATION
- Orbits as an ellipse or circle traced by MoveAlongPath with the central body
  at a FOCUS (not the centre) — faster near periapsis when Kepler's second law
  is the point, with equal-area sweeps as shaded Sectors/Polygons.
- Gravitational fields are radial and INWARD, always attractive: there is no
  repulsive case and drawing one is a physics error. The parallel with the
  electric field (both radial, both inverse-square) is worth drawing, but state
  the contrast — gravity has one sign, charge has two.
- Hertzsprung-Russell diagrams as a scatter of Dots on Axes with the main
  sequence a visible diagonal band; the temperature axis is conventionally
  REVERSED.
- Redshift as thin Rectangle spectral lines keeping their relative spacing
  while shifting bodily toward the red end — the preserved pattern is what
  identifies the shift.
- Inverse-square dimming as the same light spread over a growing area; parallax
  as a nearby star apparently shifting against fixed background Dots as the
  observation point moves.
- A gravitational "potential well" is a metaphor: do not let it imply the well
  is a physical surface."""

_GENERAL = """GENERAL SCENE (no single specialist domain applies — this is NOT permission
for a thinner or less-considered scene; it means invent the metaphor rather than
borrow one, and it deserves the SAME visual effort as any domain scene):
- This scene is an introduction, a recap, a framing question, a transition, or
  otherwise not tied to one technical domain. Build the visual from the
  lesson's PURPOSE — comparison, process, cause and effect, structure,
  hierarchy, quantity, transformation — using the core visual-storytelling
  rules already given, not a placeholder title card.
- Do not invent domain notation, axes, field lines or equations the scene does
  not actually need, and do not reach for a specialist diagram to look rigorous.
- STAY IN 2D BY DEFAULT. Use restrained z-index or opacity only when ordering,
  nesting, or foreground/background separation is part of the evidence; never
  introduce layered depth merely to make a general scene look more elaborate.
- BUILD ONE STRONG BESPOKE VISUAL, not a generic box-and-arrow diagram: a
  process as parts assembling or flowing; a comparison as two arrangements
  transforming into each other or standing side by side with a shared visual
  language; cause-and-effect as one change visibly producing another; a
  hierarchy as a structure that grows, nests, or ranks by size/position; a
  quantity as something filling, splitting, or scaling proportionally.
- USE THE FULL TOOLKIT even without a domain to anchor it: TransformFromCopy
  for a derivation-like progression, LaggedStart for parts of a whole arriving
  in order, a short ArcBetweenPoints move for something transferring or
  flowing, dim-the-rest to focus attention on one element among several. A
  When a new metaphor is genuinely needed, make it specific and visual rather
  than abstract and textual; otherwise continue an established representation
  so the learner does not have to decode a new visual language."""


_A_LEVEL_MATH_MODULES = {
    "algebra_functions": """ALGEBRA & FUNCTIONS
- Keep each manipulation anchored to the expression it came from. Use
  TransformFromCopy for substitution and rearrangement, with stable colors for
  the same term across every line.
- For composite and inverse functions, animate values through an input-machine-
  output chain; reverse the arrows for the inverse and state domain restrictions.
- For equations and inequalities, verify candidate roots and show excluded
  values or sign intervals explicitly. Do not present algebra as unexplained
  symbol replacement.""",
    "graphs": """GRAPHS
- Build axes first with meaningful ranges, then reveal intercepts, turning
  points and asymptotes before interpreting the curve.
- Show transformations by transforming the persistent curve while a parameter
  changes; keep the parent graph dimly visible for comparison.
- Use axes.c2p and axes.i2gp for every point. A graph must encode scale, domain,
  range and discontinuities accurately, not merely look curve-like.""",
    "coordinate_geometry": """COORDINATE GEOMETRY
- Derive gradient from a visible rise/run triangle and connect it to the
  coefficients in the line equation.
- For circles, show center and radius geometrically before using the equation.
  A tangent touches at one point and is perpendicular to the radius there.
- For intersections, animate the same point satisfying both loci; distinguish
  exact coordinates from visually estimated ones.""",
    "sequences_series": """SEQUENCES & SERIES
- Build recurrence terms from the preceding term and place nth-term values on a
  number line or graph so convergence, oscillation or divergence is visible.
- Show partial sums as an accumulator. For a geometric series, make the common
  ratio visible and state that an infinite sum requires abs(r) < 1.
- Preserve the distinction between a sequence of terms and its series of
  accumulated sums.""",
    "trigonometry": """TRIGONOMETRY
- Use radians for calculus and graph motion. Link a unit-circle angle,
  projection and graph point with one shared tracker.
- When solving in an interval, mark every graph intersection and map solutions
  to quadrants; never stop at the calculator's principal value.
- For identities, transform matching terms while keeping both sides visible.
  For sine/cosine rule problems, highlight the known side-angle structure that
  justifies the selected rule before showing its name.""",
    "exponentials_logarithms": """EXPONENTIALS & LOGARITHMS
- Show constant multiplicative change over equal x-intervals. Distinguish
  growth, decay, doubling time and half-life visually.
- Present logarithms as inverse functions by reflecting the exponential in
  y=x; show x > 0 as the logarithm's domain and the vertical asymptote.
- When linearising data, transform the curved relationship into the correctly
  relabelled straight-line graph and connect gradient/intercept to parameters.""",
    "differentiation": """DIFFERENTIATION
- Connect f, its moving tangent gradient and f' on aligned axes. Stationary
  points of f must line up with roots of f'.
- Make product, quotient and chain rules preserve the dependency structure;
  do not show a memorised rule without identifying inner and outer functions.
- For optimization, define the model and valid domain, solve for stationary
  candidates, classify them, and interpret the answer in context.""",
    "integration": """INTEGRATION
- Treat definite integration as signed accumulation: areas below the axis are
  negative. Show bounds moving on the same axes as the shaded region.
- Show an indefinite integral with its constant of integration and explain it
  as a family of vertical translations.
- Refine Riemann rectangles or trapezia toward the area; for substitution,
  transform the integrand, differential and limits together.""",
    "numerical_methods": """NUMERICAL METHODS
- For change-of-sign root location, mark the interval endpoints and show the
  function values with opposite signs; do not claim this proves uniqueness.
- For fixed-point iteration, use the cobweb between y=g(x) and y=x and show
  convergence or divergence from the geometry.
- For Newton-Raphson, draw each tangent and its next x-axis intercept. State the
  starting value, stopping criterion and an appropriate error bound.""",
    "vectors": """VECTORS
- Draw vectors as directed arrows with components tied to the axes. Addition is
  tip-to-tail; scalar multiplication changes magnitude and possibly direction.
- For vector equations of lines, distinguish the position vector from the
  direction vector and animate the parameter moving a point along the line.
- At intersections, show the same point satisfying both parameterizations.
  Do not imply skew 3D lines intersect merely because of a 2D projection.""",
    "statistics": """STATISTICS
- Keep sample, population, parameter and statistic visibly distinct. State the
  sampling method and expose likely sources of bias.
- Match the display to the variable: separated bars for discrete distributions,
  a continuous density curve for normal models, and proportional histogram
  area when class widths differ.
- For hypothesis tests, show H0/H1, tail direction, significance level and the
  test statistic against the critical region. Interpret in context and never
  equate correlation with causation.""",
}

_missing_a_level = sorted(set(A_LEVEL_MATH_TOPICS) - set(_A_LEVEL_MATH_MODULES))
if _missing_a_level:  # pragma: no cover
    raise RuntimeError(
        f"A-level mathematics topics without guidance: {_missing_a_level}"
    )

# AQA Physics topic overlays. These are curriculum constraints layered on top
# of the broader visual domain modules above; they deliberately do not replace
# mechanics, waves, electricity, or other reusable visual guidance.
_A_LEVEL_PHYSICS_MODULES = {
    "measurements_errors": """MEASUREMENTS AND THEIR ERRORS
- Keep measured, calculated, and accepted values visibly distinct. Show units,
  resolution, uncertainty, percentage uncertainty, and sensible significant figures.
- For graphs, show error bars only when uncertainty data is supplied or is the
  learning goal. Expose a best-fit line, gradient, intercept, and the physical
  quantity each represents only when relevant; never invent measurements to fill them.
- Treat practical observations as evidence with limitations, not as invented exact facts.""",
    "particles_radiation": """PARTICLES AND RADIATION
- Keep particle identity, charge, lepton/baryon number, and energy conservation
  explicit when particles transform or interact.
- Show photons as discrete quanta and distinguish ionising radiation types by their
  penetration, interaction, or energy where that is the teaching point.
- Do not infer a particle's identity from decorative colour alone; label the conserved quantity.""",
    "waves": """AQA WAVES
- Make amplitude, wavelength, frequency, phase, and path difference measurable on
  screen. Distinguish transverse and longitudinal motion.
- For interference, show coherent sources and a visible phase/path-difference reason
  for maxima or minima rather than presenting a static fringe pattern alone.
- Keep wave speed, frequency, and wavelength relationships dimensionally consistent.""",
    "mechanics_materials": """MECHANICS AND MATERIALS
- Use free-body diagrams on a clearly identified body, with force directions,
  relative magnitudes, and sign conventions made explicit.
- Keep displacement-time, velocity-time, and acceleration-time relationships correct;
  show gradients and areas only when they have the stated physical meaning.
- For materials, distinguish elastic behaviour, plastic behaviour, stiffness,
  stress, strain, and energy from the shape of the graph, not from labels alone.""",
    "electricity": """AQA ELECTRICITY
- Keep charge, current, potential difference, resistance, and power distinct, with
  units attached to values and the circuit path drawn unambiguously.
- For circuit changes, show what changes physically: current, potential difference,
  charge flow, or stored energy. Do not animate electrons as literal fast particles.
- I-V curves must match the component model and show the measured axes and scale.""",
    "further_mechanics_thermal": """FURTHER MECHANICS AND THERMAL PHYSICS
- For circular motion and SHM, keep tangential velocity, centripetal acceleration,
  restoring force, phase, and energy transfers physically consistent.
- For thermal physics, distinguish temperature, internal energy, work, and energy
  transfer; state the model assumptions behind gas-law or ideal-gas diagrams.
- Use SI units and make sign conventions visible when energy or work is negative.""",
    "fields": """FIELDS AND THEIR CONSEQUENCES
- Distinguish gravitational, electric, and magnetic fields by source, direction,
  force on a test object, and whether the interaction can attract or repel.
- A small representative set of field lines may communicate relative strength, but
  lines must not cross or imply unsupported three-dimensional structure. Keep
  potential and field strength distinct; avoid dense line fields that add no insight.
- For orbits, show the force/field relationship and do not confuse a potential-well
  metaphor with a literal physical surface.""",
    "nuclear_physics": """NUCLEAR PHYSICS
- Keep nucleon number, proton number, charge, mass-energy, and decay products
  conserved through each nuclear equation or transformation.
- Show radioactive decay statistically: half-life is a population trend, not a claim
  that one individual nucleus decays on a predictable schedule. Use a small sample
  or aggregate bars/curve rather than hundreds of independently animated nuclei.
- Distinguish activity, count rate, absorbed dose, and background radiation where relevant.""",
    "astrophysics": """AQA ASTROPHYSICS
- Use meaningful axes and units for spectra, luminosity, temperature, distance, and
  orbital quantities. Remember that stellar classification diagrams use their stated
  axis conventions rather than generic graph defaults.
- Keep gravitational and orbital relationships consistent with the chosen model;
  show evidence such as spectral shift or parallax before interpreting it.
- Avoid presenting an illustrative orbit, star, or field as a to-scale observation.""",
    "medical_physics": """MEDICAL PHYSICS
- Keep attenuation, absorption, penetration, frequency, wavelength, and resolution
  distinct for imaging or treatment explanations.
- Make safety and dose trade-offs visible when radiation or ultrasound is discussed;
  do not present a medical procedure as advice or invent clinical measurements.
- Label simplified anatomical or detector diagrams as models and preserve the relevant units.""",
    "engineering_physics": """ENGINEERING PHYSICS
- Tie the visual to a measurable engineering quantity: stress, strain, efficiency,
  power, energy, feedback, or material response. Keep idealisations explicit.
- Distinguish a physical system from its block-diagram model and show direction of
  energy, information, or control flow without implying a new physical law.
- Use sensible scales and units; do not invent performance data.""",
    "turning_points": """TURNING POINTS IN PHYSICS
- Present historical models as models supported or challenged by evidence, not as a
  sequence of personalities or decorative timelines.
- Show the observation, prediction, and limitation that motivate a change in theory.
- Keep modern notation and physical claims separate from historical simplifications.""",
    "electronics": """ELECTRONICS
- Keep charge flow, potential difference, component behaviour, logic state, and
  signal direction distinct. Use circuit symbols and truth tables consistently.
- For diodes, transistors, or logic gates, animate the input-to-output relationship
  and show the relevant threshold or switching condition rather than a generic pulse.
- Use measured axes and units for characteristic curves; do not imply ideal behaviour everywhere.""",
}

_missing_physics = sorted(set(A_LEVEL_PHYSICS_TOPICS) - set(_A_LEVEL_PHYSICS_MODULES))
if _missing_physics:  # pragma: no cover
    raise RuntimeError(
        f"A-level physics topics without guidance: {_missing_physics}"
    )


def build_a_level_math_section(topic: Optional[str]) -> str:
    """Return exact syllabus guidance without adding unrelated maths modules."""
    if not isinstance(topic, str):
        return ""
    key = topic.strip().lower().replace("-", "_").replace(" ", "_")
    module = _A_LEVEL_MATH_MODULES.get(key)
    if not module:
        return ""
    return f"A-LEVEL MATHEMATICS FOCUS (THIS scene only):\n{module}"


def build_a_level_physics_section(topic: Optional[str]) -> str:
    """Return exact AQA Physics guidance without adding unrelated topic blocks."""
    if not isinstance(topic, str):
        return ""
    key = topic.strip().lower().replace("&", "and")
    key = "_".join(key.replace("-", " ").split())
    key = {
        "measurements_and_errors": "measurements_errors",
        "particles_and_radiation": "particles_radiation",
        "mechanics_and_materials": "mechanics_materials",
        "further_mechanics_and_thermal_physics": "further_mechanics_thermal",
        "fields_and_their_consequences": "fields",
    }.get(key, key)
    module = _A_LEVEL_PHYSICS_MODULES.get(key)
    if not module:
        return ""
    return f"A-LEVEL PHYSICS FOCUS (AQA 7408 — THIS scene only):\n{module}"


def a_level_math_menu_for_prompt() -> str:
    """Controlled syllabus-topic menu used by the storyboard director."""
    labels = {
        "algebra_functions": "Algebra & Functions",
        "graphs": "Graphs",
        "coordinate_geometry": "Coordinate Geometry",
        "sequences_series": "Sequences & Series",
        "trigonometry": "Trigonometry",
        "exponentials_logarithms": "Exponentials & Logarithms",
        "differentiation": "Differentiation",
        "integration": "Integration",
        "numerical_methods": "Numerical Methods",
        "vectors": "Vectors",
        "statistics": "Statistics",
    }
    return "\n".join(f"  - {key}: {labels[key]}" for key in A_LEVEL_MATH_TOPICS)


def a_level_physics_menu_for_prompt() -> str:
    """Controlled AQA 7408 topic menu used by the storyboard director."""
    labels = {
        "measurements_errors": "Measurements and their errors",
        "particles_radiation": "Particles and radiation",
        "waves": "Waves",
        "mechanics_materials": "Mechanics and materials",
        "electricity": "Electricity",
        "further_mechanics_thermal": "Further mechanics and thermal physics",
        "fields": "Fields and their consequences",
        "nuclear_physics": "Nuclear physics",
        "astrophysics": "Astrophysics",
        "medical_physics": "Medical physics",
        "engineering_physics": "Engineering physics",
        "turning_points": "Turning points in physics",
        "electronics": "Electronics",
    }
    return "\n".join(f"  - {key}: {labels[key]}" for key in A_LEVEL_PHYSICS_TOPICS)


# Secondary domains and compile repairs need correctness invariants, not a
# second copy of a full generation handbook. Keeping these summaries separate
# lets the primary domain remain expressive while cross-domain scenes stay
# within the model's attention budget.
_DOMAIN_INVARIANTS = {
    "general": (
        "Keep the concrete cause, comparison, process, or structure; no title card "
        "or invented specialist notation."
    ),
    "algebra": (
        "Keep equivalent steps, domains, signs, inequality direction, Graph "
        "transformations, Sequences & series, and term identity."
    ),
    "geometry": (
        "Keep scales, angles, tangency/perpendicularity, the unit circle and lengths "
        "exact; Cosine rule is about the INCLUDED angle."
    ),
    "linear_algebra": (
        "Keep vector direction/components, basis, dimension, and each linear "
        "transformation's geometric effect exact."
    ),
    "calculus": (
        "Tie derivatives to tangent/rate, each Riemann sum and integral to signed "
        "area, and limits to the approached state; keep scales exact."
    ),
    "probability_statistics": (
        "Keep sample space/totals, parameters, axes, critical regions, and "
        "sample-versus-population distinctions exact."
    ),
    "discrete_algorithms": (
        "Keep the algorithm invariant and data state exact; pointers, indices, "
        "comparisons, and updates must match pseudocode."
    ),
    "mechanics": (
        "Keep each free-body diagram, frame, units, force ownership and conservation "
        "exact; action-reaction pairs stay on different bodies."
    ),
    "waves": (
        "Keep amplitude, wavelength, frequency, phase, direction, nodes, and path "
        "differences consistent and measurable."
    ),
    "electricity": (
        "Keep current, potential difference, I-V characteristics, Capacitors, fields, "
        "connections and units physically consistent."
    ),
    "magnetism": (
        "Keep field/current/force handedness, Cross(Circle(...)) into-page convention, "
        "flux change, and Lenz-law opposition exact."
    ),
    "optics": (
        "Measure from the normal; keep ray direction, refractive ordering, critical "
        "conditions, and actual/apparent intersections exact."
    ),
    "thermal": (
        "Keep system boundary, temperature/internal-energy distinction, particle "
        "model, transfer direction, and gas units exact."
    ),
    "quantum_nuclear": (
        "Keep quantisation, conservation, thresholds, decay identities, and "
        "model-versus-literal distinctions exact."
    ),
    "astrophysics": (
        "Keep orbit geometry, inward gravity, inverse-square meaning, reversed H-R "
        "temperature axis, spectral pattern, and model caveats exact."
    ),
}


# Keep the DSA capability menu concise: observable state transitions matter
# more than fixed panel dimensions or a long styling recipe.
_DISCRETE_ALGORITHMS = """DISCRETE STRUCTURES & ALGORITHMS (DSA, ARRAYS & TERMINAL VISUALS)
- STRICT DOMAIN SCOPING RULE (CRITICAL): the split-screen Code Terminal & Data
  Structure Arena is ONLY to be used when code execution itself is taught.
  DO NOT render a Code Terminal in Geometry, Trigonometry, Calculus or Physics,
  nor in a general concept scene. For an algorithm, keep the data state dominant;
  pseudocode is a short synchronized trace, never a wall of text.
- Glassmorphic IDE & Code Terminal Styling: use restrained surfaces only when
  useful. Left Panel (x = -3.5): data/memory state. Right Panel (x = +3.5):
  short pseudocode. Syntax Color Palette must keep variables, control flow, and
  values semantically stable. An Active Line Tracker may mark the executed line.
- Show one invariant and one state transition per beat. Keep indices, pointer
  positions, comparisons, accumulator values, and resulting data exactly in sync.
- Pattern 1: Linear traversal/accumulation â€” move one index and update one value.
- Pattern 2: Search/occurrences â€” distinguish tested, rejected, and matched cells.
- Pattern 3: Swap/reverse/copy/merge/compact â€” move persistent cells; do not redraw.
- Pattern 4: Hash/set/frequency map â€” TransformFromCopy a key into its bucket/count.
- Pattern 5: Two pointers â€” show the comparison that justifies moving L or R.
- Pattern 6: Sorting â€” animate position changes while preserving item identity.
- Pattern 7: Prefix/suffix accumulation â€” derive each entry from its visible inputs.
- Pattern 8: Matrix traversal/transpose â€” keep row/column coordinates explicit.
- Pattern 9: Sliding window â€” resize one window outline as L/R move; update its state.
- Pattern 10: Range query â€” connect the selected prefix entries to P[R]-P[L-1].
- Pattern 11: Binary search â€” mark mid, compare, then dim only the eliminated half.
- Pattern 12: Intermediate two pointers â€” keep anchor, bounds, and objective visible.
- Pattern 13: Kadane/subarray DP â€” compare extend versus restart, then update best.
- Pattern 14: Intervals â€” align on one number line and morph overlaps into their union.
- Pattern 15: Spiral/rotation/transpose â€” expose boundaries or diagonal symmetry.
- Pattern 16: Greedy arrays â€” show the maintained reach/choice invariant before moving.
- Prefer discrete transforms for discrete algorithms. Continuous tracking is only
  for a genuinely continuous pointer sweep and must follow the shared render-cost rules."""


_GEOMETRY = """GEOMETRY, COORDINATE GEOMETRY & TRIGONOMETRY
- Coordinate geometry: use meaningful Axes scales and axes.c2p. Make gradient
  visible with a rise/run triangle. A circle's center/radius must match its
  equation; a tangent touches once and is perpendicular to the radius there.
- Trigonometry â€” THE SWEEP: when angle-to-ratio is the objective, ONE
  ValueTracker holds the angle and drives the unit circle radius, its projection,
  and the matching graph point. The graph is GENERATED by the sweep, not traced
  over a finished curve. The general rule is inverted here: the general
  "use Rotate sparingly" caution does NOT apply here because
  the angle IS the variable. The vertical drop from the circle point to the axis IS sin
  theta and the horizontal offset IS cos theta; sine is a projection, not a number
  from a table. Keep both color-linked and measurable.
- For tan theta, extend the radius to the tangent x=1 so its height shows
  sin(theta)/cos(theta) and its growth near PI/2 explains the asymptote.
- Show small-angle approximations in radians by comparing actual curves near zero.
  Explain SCALE INVARIANCE by resizing a similar right triangle while the ratio
  opp/hyp stays FIXED.
- Solving trig equations IN AN INTERVAL: intersect the curve with y=k over the
  full interval, Dot EVERY intersection, and connect them to the correct
  quadrants. Never show only the principal value.
- The Pythagorean identity is not a fact to memorise, it is Pythagoras: the unit
  circle triangle has hypotenuse 1. Mark Angle/RightAngle, not visual guesswork.
- Sine rule: use a genuine non-right triangle with each side-angle PAIR sharing a
  stable color. Cosine rule is about the INCLUDED angle; show GENERALISED
  PYTHAGORAS by sweeping that angle toward 90 degrees so the -2ab cos(C) term
  can shrink to nothing.
- CHOOSING WHICH RULE is the actual exam skill: light a complete opposite pair
  for sine rule, or two sides plus the included angle (or three sides) for cosine
  rule; let those quantities select the rule on screen before its name appears.
- Bearings are measured CLOCKWISE from north and written with three figures
  (065°, not 65°); another direction is a convention error.
- In a real context, show the ABSTRACTION happening: retain the useful context
  behind the precise triangle with restrained set_z_index and opacity.
- For CAST/quadrant signs, shade the relevant sector and connect sign to the
  coordinate projection. RENDER COST: prefer reactive geometry over rebuilding
  glyph-based Text every frame. Use ONE always_redraw returning a VGroup for the
  short coupled construction, then clear it."""


_MODULES = {
    "general": _GENERAL,
    "algebra": _ALGEBRA,
    "geometry": _GEOMETRY,
    "linear_algebra": _LINEAR_ALGEBRA,
    "calculus": _CALCULUS,
    "probability_statistics": _PROBABILITY_STATISTICS,
    "discrete_algorithms": _DISCRETE_ALGORITHMS,
    "mechanics": _MECHANICS,
    "waves": _WAVES,
    "electricity": _ELECTRICITY,
    "magnetism": _MAGNETISM,
    "optics": _OPTICS,
    "thermal": _THERMAL,
    "quantum_nuclear": _QUANTUM_NUCLEAR,
    "astrophysics": _ASTROPHYSICS,
}

# Fail loudly at import if the taxonomy and the modules ever drift apart.
_missing = sorted(set(DOMAIN_TAGS) - set(_MODULES))
if _missing:  # pragma: no cover - guards a developer mistake, not runtime input
    raise RuntimeError(f"domain tags without a guidance module: {_missing}")


def known_tags() -> Sequence[str]:
    """The controlled taxonomy, in canonical order."""
    return DOMAIN_TAGS


_TAG_ALIASES = {
    # Geometry & Trigonometry
    "trigonometry": "geometry",
    "trig": "geometry",
    "triangles": "geometry",
    "vector_geometry": "geometry",
    # Probability & Statistics
    "stats": "probability_statistics",
    "probability": "probability_statistics",
    "statistics": "probability_statistics",
    # Calculus
    "diff_eq": "calculus",
    "differential_equations": "calculus",
    "integration": "calculus",
    "derivatives": "calculus",
    "differentiation": "calculus",
    # Discrete & Algorithms
    "binary_search": "discrete_algorithms",
    "algorithms": "discrete_algorithms",
    "algorithm": "discrete_algorithms",
    "sorting": "discrete_algorithms",
    "dsa": "discrete_algorithms",
    "array": "discrete_algorithms",
    "arrays": "discrete_algorithms",
    "two_pointers": "discrete_algorithms",
    "two_pointer": "discrete_algorithms",
    "hashing": "discrete_algorithms",
    "hash_map": "discrete_algorithms",
    "hash_set": "discrete_algorithms",
    "prefix_sum": "discrete_algorithms",
    "matrix_traversal": "discrete_algorithms",
    "sliding_window": "discrete_algorithms",
    "kadane": "discrete_algorithms",
    "kadanes_algorithm": "discrete_algorithms",
    "intervals": "discrete_algorithms",
    "interval_merge": "discrete_algorithms",
    "greedy": "discrete_algorithms",
    "greedy_array": "discrete_algorithms",
    # Mechanics
    "shm": "mechanics",
    "harmonic_motion": "mechanics",
    # Waves
    "standing_waves": "waves",
    "superposition": "waves",
    # Electricity
    "circuits": "electricity",
    "circuit": "electricity",
    # Magnetism
    "induction": "magnetism",
    "electromagnetic_induction": "magnetism",
    # Optics
    "refraction": "optics",
    "lenses": "optics",
    # Quantum & Nuclear
    "energy_levels": "quantum_nuclear",
    "spectra": "quantum_nuclear",
    "photons": "quantum_nuclear",
}


def normalize_tags(tags: Optional[Iterable[str]]) -> List[str]:
    """Filter to known tags, de-duplicate (first wins), and bound the count.

    Defensive: routing must never crash scene generation. Unknown tags are
    mapped via aliases or rejected at the schema boundary; anything odd that
    reaches here is dropped and the safe "general" default applies.
    """
    out: List[str] = []
    for tag in tags or ():
        if not isinstance(tag, str):
            continue
        key = tag.strip().lower().replace("-", "_").replace(" ", "_")
        key = _TAG_ALIASES.get(key, key)
        if key in _MODULES and key not in out:
            out.append(key)
    if not out:
        return ["general"]
    # A specialist tag makes a co-selected "general" meaningless.
    if len(out) > 1:
        out = [t for t in out if t != "general"] or ["general"]
    return out[:MAX_TOTAL_DOMAIN_TAGS]


def modules_for(tags: Optional[Iterable[str]]) -> List[str]:
    """Return the selected tags (normalized) — the audit view of routing."""
    return normalize_tags(tags)


def build_domain_section(
    tags: Optional[Iterable[str]], *, compact_subject: bool = False,
) -> str:
    """Assemble the domain guidance block for the selected tags only.

    A bare "general" scene gets the short general module without the accuracy
    preamble (it makes no domain claims); any specialist scene gets the
    accuracy rule plus its 1-3 modules, primary first.
    """
    selected = normalize_tags(tags)
    if selected == ["general"]:
        return f"{_DOMAIN_HEADER}\n\n{_GENERAL}"
    primary, *secondary = selected
    body = _MODULES[primary]
    if secondary:
        checks = "\n".join(
            f"- {tag}: {_DOMAIN_INVARIANTS[tag]}" for tag in secondary
        )
        body += (
            "\n\nSECONDARY DOMAIN CHECKS (correctness only; primary visual leads):\n"
            + checks
        )
    subject_contract = _subject_execution_contract(primary, compact_subject)
    sections = [_DOMAIN_HEADER, _ACCURACY_RULE, subject_contract, body]
    return "\n\n".join(section for section in sections if section)


def build_domain_repair_section(tags: Optional[Iterable[str]]) -> str:
    """Compact subject invariants for a technical source repair.

    Repair already receives the complete working code and storyboard intent.
    Re-sending generation recipes distracts from the failing statement and can
    add thousands of tokens to the slowest model call, so repairs receive only
    the invariants that must survive the patch.
    """
    selected = normalize_tags(tags)
    if selected == ["general"]:
        return ""
    subject_contract = _subject_execution_contract(selected[0], compact=True)
    checks = "\n".join(
        f"- {tag}: {_DOMAIN_INVARIANTS[tag]}" for tag in selected
    )
    return (
        "DOMAIN REPAIR INVARIANTS (preserve these while making the smallest fix):\n"
        "- Keep every already-correct equation, scale, unit, direction, mapping, "
        "and cause/effect relationship unchanged.\n"
        f"{subject_contract}\n"
        f"{checks}"
    )


def tag_menu_for_prompt() -> str:
    """The taxonomy rendered for the storyboard prompt (one line per tag)."""
    descriptions = {
        "general": "intros, recaps, framing questions, non-specialist scenes",
        "algebra": "expressions, functions, graph transformations, exponentials/logs, sequences & series",
        "geometry": "coordinate geometry, circles, triangles, trigonometry, angles",
        "linear_algebra": "vectors, vector geometry, matrices, transformations, determinants, eigenvectors",
        "calculus": "limits, differentiation, integration, area/accumulation, numerical methods",
        "probability_statistics": "probability, distributions, sampling, hypothesis testing, data displays",
        "discrete_algorithms": "sets, logic, graphs/networks, algorithms, recursion",
        "mechanics": "kinematics, forces, moments, energy, momentum, circular motion, SHM",
        "waves": "wave properties, superposition, standing waves, interference, sound",
        "electricity": "current, voltage, resistance, circuits, capacitors, electric fields",
        "magnetism": "magnetic fields, motor effect, electromagnetic induction",
        "optics": "reflection, refraction, lenses, mirrors, ray diagrams",
        "thermal": "temperature, heat transfer, changes of state, gas laws",
        "quantum_nuclear": "photons, energy levels, particle physics, radioactivity, nuclear energy",
        "astrophysics": "orbits, gravitation, stars, cosmology, redshift",
    }
    return "\n".join(f"  - {t}: {descriptions[t]}" for t in DOMAIN_TAGS)
