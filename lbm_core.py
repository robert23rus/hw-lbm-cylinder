"""Two-dimensional, isothermal D2Q9 BGK flow in a channel with a circular cylinder.

All solver quantities are in lattice units (dx=dt=1). The input velocity is
the cross-sectional mean of the continuous parabolic inlet profile.
"""

import math
import operator

import numpy as np
from numba import njit


# E, N, W, S, NE, NW, SW, SE follow the rest population. Positive y points up.
CX = np.array([0, 1, 0, -1, 0, 1, -1, -1, 1], dtype=np.int64)
CY = np.array([0, 0, 1, 0, -1, 1, 1, -1, -1], dtype=np.int64)
OPPOSITE = np.array([0, 3, 4, 1, 2, 7, 8, 5, 6], dtype=np.int64)
WEIGHTS = np.array([4/9, 1/9, 1/9, 1/9, 1/9, 1/36, 1/36, 1/36, 1/36])


def equilibrium(rho, ux, uy):
    """Equilibrium populations with direction as the leading array dimension."""
    rho, ux, uy = np.broadcast_arrays(rho, ux, uy)
    u2 = ux**2 + uy**2
    populations = []
    for cx, cy, weight in zip(CX, CY, WEIGHTS):
        cu = cx * ux + cy * uy
        populations.append(rho * weight * (1 + 3*cu + 4.5*cu**2 - 1.5*u2))
    return np.array(populations)


@njit(inline="always")
def _collide(f, g, y, x, omega, inlet, west):
    # Pull the nine populations from neighbouring post-collision nodes.
    a = f[0, y, x]
    b = f[1, y, x-1]
    c = f[2, y-1, x]
    d = f[3, y, x+1]
    e = f[4, y+1, x]
    ne = f[5, y-1, x-1]
    nw = f[6, y-1, x+1]
    sw = f[7, y+1, x+1]
    se = f[8, y+1, x-1]
    if west:
        # Zou-He velocity boundary, with prescribed uy=0. Axis and diagonal
        # unknowns are reconstructed from the six known populations.
        rho = (a+c+e+2*(d+nw+sw)) / (1-inlet)
        jx = rho*inlet
        b = d + (2/3)*jx
        ne = sw + (e-c)/2 + jx/6
        se = nw + (c-e)/2 + jx/6
    rho = (a+b+d) + (c+e) + (ne+sw) + (nw+se)
    ux = ((b-d) + (ne-sw) + (se-nw))/rho
    uy = ((c-e) + (ne-sw) + (nw-se))/rho
    base = 1 - 1.5*(ux*ux + uy*uy)
    # Pair opposite directions to reuse the quadratic terms.
    retain = 1-omega
    r9 = rho*(omega/9)
    r36 = r9/4
    g[0, y, x] = retain*a + 4*r9*base
    u = 3*ux
    even = base + .5*u*u
    g[1, y, x] = retain*b + r9*(even+u)
    g[3, y, x] = retain*d + r9*(even-u)
    u = 3*uy
    even = base + .5*u*u
    g[2, y, x] = retain*c + r9*(even+u)
    g[4, y, x] = retain*e + r9*(even-u)
    u = 3*(ux+uy)
    even = base + .5*u*u
    g[5, y, x] = retain*ne + r36*(even+u)
    g[7, y, x] = retain*sw + r36*(even-u)
    u = 3*(uy-ux)
    even = base + .5*u*u
    g[6, y, x] = retain*nw + r36*(even+u)
    g[8, y, x] = retain*se + r36*(even-u)
    if west:
        # Filter unresolved higher-order kinetic moments introduced by the
        # boundary reconstruction. Project the reconstructed nonequilibrium
        # distribution onto its second-order Hermite (stress) moments.
        pxx = b+d+ne+nw+sw+se-rho*(1/3+ux*ux)
        pyy = c+e+ne+nw+sw+se-rho*(1/3+uy*uy)
        pxy = (ne+sw)-(nw+se)-rho*ux*uy
        for q in range(9):
            vx, vy, w = CX[q], CY[q], WEIGHTS[q]
            cu = vx*ux + vy*uy
            eq = rho*w*(base+3*cu+4.5*cu*cu)
            stress = (vx*vx-1/3)*pxx + (vy*vy-1/3)*pyy + 2*vx*vy*pxy
            g[q, y, x] = eq + retain*4.5*w*stress


@njit(cache=True, nogil=True, error_model="numpy")
def _advance(f, g, links, solid_nodes, inlet, omega, steps):
    ny, nx = f.shape[1]-2, f.shape[2]-2
    fx = fy = 0.
    for _ in range(steps):
        # Halfway bounce-back at horizontal walls, for each receiving node.
        for x in range(1, nx+1):
            f[2, 0, x] = f[4, 1, x]
            f[5, 0, x-1] = f[7, 1, x]
            f[6, 0, x+1] = f[8, 1, x]
            f[4, ny+1, x] = f[2, ny, x]
            f[7, ny+1, x+1] = f[5, ny, x]
            f[8, ny+1, x-1] = f[6, ny, x]
        # Each solid link stores its reflected value in the source ghost slot.
        # Incident momentum minus reflected momentum gives force on the body.
        fx = fy = 0.
        for k in range(len(links)):
            y, x, q = links[k]
            value = f[q, y, x]
            f[OPPOSITE[q], y+CY[q], x+CX[q]] = value
            fx += 2*CX[q]*value
            fy += 2*CY[q]*value
        for y in range(1, ny+1):
            _collide(f, g, y, 1, omega, inlet[y-1], True)
            for x in range(2, nx):
                _collide(f, g, y, x, omega, 0., False)
            # Pressure outlet by nonequilibrium extrapolation. Copy the
            # neighbouring velocity and post-collision nonequilibrium part;
            # replacing only the equilibrium density fixes rho_out=1.
            inside = nx-1
            rho_i = jx = jy = 0.
            for q in range(9):
                value = g[q, y, inside]
                rho_i += value
                jx += CX[q]*value
                jy += CY[q]*value
            ux, uy = jx/rho_i, jy/rho_i
            base = 1-1.5*(ux*ux+uy*uy)
            for q in range(9):
                cu = CX[q]*ux + CY[q]*uy
                g[q, y, nx] = g[q, y, inside] + (1-rho_i)*WEIGHTS[q]*(base+3*cu+4.5*cu*cu)
        # Ghost populations inside the body are disposable. Resetting keeps
        # their internal evolution bounded, including at higher Reynolds numbers.
        for k in range(len(solid_nodes)):
            y, x = solid_nodes[k]
            for q in range(9):
                g[q, y, x] = WEIGHTS[q]
        f, g = g, f
    return fx, fy


class Solver:
    """DFG channel of length 22D and height about 4.1D, centre at (2D, 2D).

    x coordinates include the inlet and outlet. Row j is at y=j+0.5, halfway
    between the wall planes at y=0 and y=ny. For nonintegral 4.1D the height
    is rounded to the nearest integer lattice spacing.
    """

    def __init__(self, diameter, re, mean_speed, with_cylinder=True):
        if isinstance(diameter, bool):
            raise ValueError("diameter must be an integer of at least 6")
        self.diameter = operator.index(diameter)
        self.re, self.mean_speed = float(re), float(mean_speed)
        if self.diameter < 6 or not math.isfinite(self.re) or self.re <= 0:
            raise ValueError("diameter >= 6 and finite Re > 0 required")
        if not 0 < self.mean_speed < 0.1:
            raise ValueError("mean_speed must be positive and below 0.1")
        self.nx, self.ny = 22*self.diameter+1, round(4.1*self.diameter)
        self.nu = self.mean_speed*self.diameter/self.re
        self.tau = 0.5 + 3*self.nu
        if not 0.5 < self.tau < math.inf:
            raise ValueError("unrepresentable BGK relaxation time")
        self.omega = 1/self.tau
        self.step = 0
        self.drag = self.lift = 0.
        y, x = np.ogrid[:self.ny, :self.nx]
        ypos = y+0.5
        self.solid = ((x-2*self.diameter)**2 + (ypos-2*self.diameter)**2
                      <= (self.diameter/2)**2) & bool(with_cylinder)
        self._nodes = np.ascontiguousarray(np.argwhere(self.solid)+1)
        self._inlet = (6*self.mean_speed*(ypos/self.ny)*(1-ypos/self.ny)).ravel()
        self.probe_index = (int(np.argmin(abs(ypos-2*self.diameter))), 4*self.diameter)
        # One link per fluid-to-solid crossing. The cylinder is entirely
        # interior, so shifting its mask cannot wrap it across a domain face.
        links = []
        for q in range(1, 9):
            neighbour = np.roll(self.solid, (-CY[q], -CX[q]), axis=(0, 1))
            ys, xs = np.nonzero(neighbour & ~self.solid)
            links.extend(zip(ys+1, xs+1, np.full(len(ys), q)))
        self._links = np.asarray(links, dtype=np.int64).reshape(-1, 3)
        ux = np.broadcast_to(self._inlet[:, None], self.solid.shape).copy()
        ux[self.solid] = 0.
        self._f = np.zeros((9, self.ny+2, self.nx+2))
        self._f[:, 1:-1, 1:-1] = equilibrium(1., ux, 0.)
        self._g = np.zeros_like(self._f)

    def advance(self, steps):
        """Advance by an integral number of time steps and update cylinder force coefficients."""
        steps = operator.index(steps)
        if steps < 0:
            raise ValueError("steps must be nonnegative")
        if steps == 0:
            return
        fx, fy = _advance(self._f, self._g, self._links, self._nodes,
                          self._inlet, self.omega, steps)
        if steps % 2:
            self._f, self._g = self._g, self._f
        self.step += steps
        scale = 2/(self.mean_speed**2*self.diameter)
        self.drag, self.lift = fx*scale, fy*scale
        if not math.isfinite(self.drag+self.lift+self.probe_y):
            raise FloatingPointError(f"non-finite LBM solution at step {self.step}")

    @property
    def probe_y(self):
        """Transverse velocity at the cell nearest (4D, 2D)."""
        y, x = self.probe_index
        f = self._f[:, y+1, x+1]
        return float(CY @ f / f.sum())

    def fields(self):
        """Return (rho, ux, uy) of shape (ny,nx); solid cells contain rest equilibrium."""
        f = self._f[:, 1:-1, 1:-1]
        rho = f.sum(axis=0)
        ux = ((f[1]-f[3])+(f[5]-f[7])+(f[8]-f[6])) / rho
        uy = ((f[2]-f[4])+(f[5]-f[7])+(f[6]-f[8])) / rho
        if not np.all(np.isfinite(rho) & np.isfinite(ux) & np.isfinite(uy) & (rho > 0)):
            raise FloatingPointError(f"nonphysical LBM field at step {self.step}")
        return rho, ux, uy
