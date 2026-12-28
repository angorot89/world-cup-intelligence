"use client";

import { OrbitControls } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";

import type { DetailedSimulation, ReplayEvent } from "@/lib/api/client";

import { coordinateAt } from "./timeline";

// Real pitch dimensions in metres. The engine emits coordinates in this space
// (105 x 68) for tracked events; the renderer never invents its own geometry.
const PITCH_L = 105;
const PITCH_W = 68;
const HALF_L = PITCH_L / 2;
const HALF_W = PITCH_W / 2;
const LINE_COLOR = "#eafff2";
const TEAM_A = "#38bdf8";
const TEAM_B = "#f43f5e";
const NIGHT = "#04150d";

type Point = { x: number; y: number };
type World = [number, number];
type SampledPlayer = {
  playerId: string;
  teamId: string;
  shirtNumber: number;
  world: World;
};
type TrackPoint = { sec: number; x: number; y: number };
type Track = { teamId: string; shirtNumber: number; points: TrackPoint[] };

// Distance beyond which a single-event position change that immediately reverts
// is treated as a set-piece spike rather than real movement.
const SPIKE_DISTANCE = 30;

// Build one cleaned position track per player from the whole timeline:
//  - drop sentinel corner placeholders,
//  - collapse duplicate-timestamp events (keep the first reading),
//  - replace isolated spikes (a lone position far from both neighbours, which
//    agree with each other) with the midpoint of those neighbours.
// The tracks are then sampled by time so figures move along a smooth path
// instead of darting to transient set-piece coordinates. Positions still come
// only from engine snapshots.
function buildTracks(
  events: ReplayEvent[],
  domain: { mx: number; my: number },
): Map<string, Track> {
  const isSentinel = (point: Point) =>
    (point.x <= 0.5 || point.x >= domain.mx - 0.5) &&
    (point.y <= 0.5 || point.y >= domain.my - 0.5);
  const tracks = new Map<string, Track>();
  for (const event of events) {
    for (const state of event.playerStates) {
      if (isSentinel(state.position)) continue;
      let track = tracks.get(state.playerId);
      if (!track) {
        track = { teamId: state.teamId, shirtNumber: state.shirtNumber, points: [] };
        tracks.set(state.playerId, track);
      }
      const last = track.points[track.points.length - 1];
      if (last && last.sec === event.matchSecond) continue;
      track.points.push({
        sec: event.matchSecond,
        x: state.position.x,
        y: state.position.y,
      });
    }
  }
  for (const track of tracks.values()) {
    const points = track.points;
    for (let i = 1; i < points.length - 1; i += 1) {
      const previous = points[i - 1];
      const current = points[i];
      const next = points[i + 1];
      if (!previous || !current || !next) continue;
      const toPrev = Math.hypot(current.x - previous.x, current.y - previous.y);
      const toNext = Math.hypot(current.x - next.x, current.y - next.y);
      const span = Math.hypot(previous.x - next.x, previous.y - next.y);
      if (toPrev > SPIKE_DISTANCE && toNext > SPIKE_DISTANCE && span < SPIKE_DISTANCE) {
        current.x = (previous.x + next.x) / 2;
        current.y = (previous.y + next.y) / 2;
      }
    }
  }
  return tracks;
}

function sampleTrack(points: TrackPoint[], second: number): Point | null {
  if (points.length === 0) return null;
  let index = 0;
  let low = 0;
  let high = points.length - 1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    const point = points[mid];
    if (point && point.sec <= second) {
      index = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  const a = points[index];
  if (!a) return null;
  const b = points[index + 1] ?? a;
  const span = Math.max(0.001, b.sec - a.sec);
  const t = Math.min(1, Math.max(0, (second - a.sec) / span));
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
}

// The event engine emits coordinates on a fixed pitch (0..105 x, 0..68 y). We
// derive one stable domain from the whole timeline instead of guessing per
// event: a per-event heuristic flips scale whenever the player count changes and
// teleports everyone. The metre floors keep the mapping correct even for a
// simulation whose sampled coordinates never quite reach the touchlines.
function computeDomain(events: ReplayEvent[]): { mx: number; my: number } {
  let mx = PITCH_L;
  let my = PITCH_W;
  for (const event of events) {
    for (const state of event.playerStates) {
      if (state.position.x > mx) mx = state.position.x;
      if (state.position.y > my) my = state.position.y;
    }
    for (const point of [
      event.start,
      event.end,
      event.ballStart,
      event.ballEnd,
    ]) {
      if (!point) continue;
      if (point.x > mx) mx = point.x;
      if (point.y > my) my = point.y;
    }
  }
  return { mx, my };
}

function makeProjector(domain: { mx: number; my: number }) {
  return (point: Point): World => [
    (Math.min(domain.mx, Math.max(0, point.x)) / domain.mx - 0.5) * PITCH_L,
    (Math.min(domain.my, Math.max(0, point.y)) / domain.my - 0.5) * PITCH_W,
  ];
}

// Beyond this metre distance a target is a genuine reposition (corner taker to
// the flag, a substitution) rather than motion, so snap instead of gliding the
// figure across the whole pitch.
const SNAP_DISTANCE = 24;

function useNumberTexture(value: string) {
  return useMemo(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 128;
    canvas.height = 128;
    const context = canvas.getContext("2d");
    if (context) {
      context.font =
        "bold 76px ui-sans-serif, system-ui, -apple-system, sans-serif";
      context.textAlign = "center";
      context.textBaseline = "middle";
      context.lineJoin = "round";
      context.lineWidth = 11;
      context.strokeStyle = "rgba(4,18,11,0.95)";
      context.strokeText(value, 64, 68);
      context.fillStyle = "#ffffff";
      context.fillText(value, 64, 68);
    }
    const texture = new THREE.CanvasTexture(canvas);
    texture.anisotropy = 8;
    texture.needsUpdate = true;
    return texture;
  }, [value]);
}

function NumberSprite({ value }: { value: string }) {
  const texture = useNumberTexture(value);
  return (
    <sprite position={[0, 3.35, 0]} scale={[2.3, 2.3, 2.3]}>
      <spriteMaterial map={texture} transparent depthWrite={false} />
    </sprite>
  );
}

// A small stylised player figure: shadow disc, jersey torso, head, optional
// pulsing selection ring and floating shirt number.
function Player({
  target,
  color,
  selected,
  number,
  showNames,
}: {
  target: World;
  color: string;
  selected: boolean;
  number: string;
  showNames: boolean;
}) {
  const group = useRef<THREE.Group>(null);
  const ring = useRef<THREE.Mesh>(null);
  useFrame((state, delta) => {
    const node = group.current;
    if (node) {
      const dx = target[0] - node.position.x;
      const dz = target[1] - node.position.z;
      if (Math.hypot(dx, dz) > SNAP_DISTANCE) {
        node.position.x = target[0];
        node.position.z = target[1];
      } else {
        const ease = Math.min(1, delta * 9);
        node.position.x += dx * ease;
        node.position.z += dz * ease;
      }
    }
    if (selected && ring.current) {
      ring.current.scale.setScalar(
        1 + Math.sin(state.clock.elapsedTime * 4) * 0.14,
      );
    }
  });
  return (
    <group ref={group} position={[target[0], 0, target[1]]}>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.04, 0]}>
        <circleGeometry args={[1.5, 20]} />
        <meshBasicMaterial color="#000000" transparent opacity={0.3} />
      </mesh>
      <mesh position={[0, 1.0, 0]} castShadow>
        <cylinderGeometry args={[0.5, 0.85, 1.9, 20]} />
        <meshStandardMaterial
          color={color}
          roughness={0.5}
          metalness={0.05}
          emissive={color}
          emissiveIntensity={selected ? 0.5 : 0.12}
        />
      </mesh>
      <mesh position={[0, 2.28, 0]} castShadow>
        <sphereGeometry args={[0.42, 20, 20]} />
        <meshStandardMaterial color="#f0d2b6" roughness={0.7} />
      </mesh>
      {selected ? (
        <mesh ref={ring} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.07, 0]}>
          <ringGeometry args={[1.7, 2.15, 32]} />
          <meshBasicMaterial color="#facc15" transparent opacity={0.9} />
        </mesh>
      ) : null}
      {showNames ? <NumberSprite value={number} /> : null}
    </group>
  );
}

function Ball({ target, lift }: { target: World; lift: number }) {
  const group = useRef<THREE.Group>(null);
  const sphere = useRef<THREE.Mesh>(null);
  useFrame((_, delta) => {
    const ease = Math.min(1, delta * 9);
    if (group.current) {
      const dx = target[0] - group.current.position.x;
      const dz = target[1] - group.current.position.z;
      if (Math.hypot(dx, dz) > SNAP_DISTANCE * 1.5) {
        group.current.position.x = target[0];
        group.current.position.z = target[1];
      } else {
        group.current.position.x += dx * ease;
        group.current.position.z += dz * ease;
      }
    }
    if (sphere.current) {
      sphere.current.position.y += (0.5 + lift - sphere.current.position.y) * ease;
    }
  });
  return (
    <group ref={group} position={[target[0], 0, target[1]]}>
      <mesh ref={sphere} position={[0, 0.5, 0]} castShadow>
        <sphereGeometry args={[0.5, 24, 24]} />
        <meshStandardMaterial
          color="#f8fafc"
          roughness={0.35}
          emissive="#ffffff"
          emissiveIntensity={0.18}
        />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.05, 0]}>
        <circleGeometry args={[0.55, 16]} />
        <meshBasicMaterial color="#000000" transparent opacity={0.28} />
      </mesh>
    </group>
  );
}

// Constant-width pitch line drawn as a thin flat box so it reads crisply from
// any camera angle (plain GL lines are always one device pixel wide).
function LineSeg({
  a,
  b,
  width = 0.22,
  color = LINE_COLOR,
}: {
  a: World;
  b: World;
  width?: number;
  color?: string;
}) {
  const dx = b[0] - a[0];
  const dz = b[1] - a[1];
  const length = Math.hypot(dx, dz);
  const angle = Math.atan2(dz, dx);
  return (
    <mesh
      position={[(a[0] + b[0]) / 2, 0.06, (a[1] + b[1]) / 2]}
      rotation={[0, -angle, 0]}
      receiveShadow
    >
      <boxGeometry args={[length + width, 0.05, width]} />
      <meshStandardMaterial
        color={color}
        emissive={color}
        emissiveIntensity={0.2}
        roughness={0.6}
      />
    </mesh>
  );
}

function boxLines(
  minX: number,
  maxX: number,
  minZ: number,
  maxZ: number,
): Array<[World, World]> {
  return [
    [
      [minX, minZ],
      [maxX, minZ],
    ],
    [
      [maxX, minZ],
      [maxX, maxZ],
    ],
    [
      [maxX, maxZ],
      [minX, maxZ],
    ],
    [
      [minX, maxZ],
      [minX, minZ],
    ],
  ];
}

function Goal({ side }: { side: 1 | -1 }) {
  const postHalf = 7.32 / 2;
  const height = 2.44;
  const x = side * HALF_L;
  const depth = side * 2.2;
  return (
    <group>
      {[-postHalf, postHalf].map((z) => (
        <mesh key={z} position={[x, height / 2, z]} castShadow>
          <boxGeometry args={[0.16, height, 0.16]} />
          <meshStandardMaterial color="#ffffff" roughness={0.4} />
        </mesh>
      ))}
      <mesh position={[x, height, 0]} castShadow>
        <boxGeometry args={[0.16, 0.16, postHalf * 2]} />
        <meshStandardMaterial color="#ffffff" roughness={0.4} />
      </mesh>
      <mesh position={[x + depth / 2, height / 2, 0]}>
        <boxGeometry args={[Math.abs(depth), height, postHalf * 2]} />
        <meshStandardMaterial
          color="#dbeafe"
          transparent
          opacity={0.12}
          side={THREE.DoubleSide}
          roughness={1}
        />
      </mesh>
    </group>
  );
}

function PitchMarkings() {
  const boxDepth = 16.5;
  const boxHalf = 40.32 / 2;
  const sixDepth = 5.5;
  const sixHalf = 18.32 / 2;
  const segments: Array<[World, World]> = [
    ...boxLines(-HALF_L, HALF_L, -HALF_W, HALF_W),
    [
      [0, -HALF_W],
      [0, HALF_W],
    ],
  ];
  for (const side of [-1, 1] as const) {
    segments.push(
      ...boxLines(
        side === 1 ? HALF_L - boxDepth : -HALF_L,
        side === 1 ? HALF_L : -HALF_L + boxDepth,
        -boxHalf,
        boxHalf,
      ),
      ...boxLines(
        side === 1 ? HALF_L - sixDepth : -HALF_L,
        side === 1 ? HALF_L : -HALF_L + sixDepth,
        -sixHalf,
        sixHalf,
      ),
    );
  }
  return (
    <group>
      {segments.map((segment, index) => (
        <LineSeg key={index} a={segment[0]} b={segment[1]} />
      ))}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.06, 0]}>
        <ringGeometry args={[9.05, 9.28, 72]} />
        <meshStandardMaterial
          color={LINE_COLOR}
          emissive={LINE_COLOR}
          emissiveIntensity={0.2}
        />
      </mesh>
      {[0, HALF_L - 11, -(HALF_L - 11)].map((x) => (
        <mesh
          key={x}
          rotation={[-Math.PI / 2, 0, 0]}
          position={[x, 0.06, 0]}
        >
          <circleGeometry args={[0.3, 12]} />
          <meshStandardMaterial
            color={LINE_COLOR}
            emissive={LINE_COLOR}
            emissiveIntensity={0.2}
          />
        </mesh>
      ))}
      <Goal side={1} />
      <Goal side={-1} />
    </group>
  );
}

function PitchGround({ showTacticalZones }: { showTacticalZones: boolean }) {
  const stripes = 14;
  return (
    <group>
      <mesh
        rotation={[-Math.PI / 2, 0, 0]}
        position={[0, -0.02, 0]}
        receiveShadow
      >
        <planeGeometry args={[PITCH_L + 20, PITCH_W + 20]} />
        <meshStandardMaterial color="#0a5730" roughness={0.98} />
      </mesh>
      {Array.from({ length: stripes }, (_, index) => (
        <mesh
          key={index}
          rotation={[-Math.PI / 2, 0, 0]}
          position={[-HALF_L + (PITCH_L / stripes) * (index + 0.5), 0, 0]}
          receiveShadow
        >
          <planeGeometry args={[PITCH_L / stripes, PITCH_W]} />
          <meshStandardMaterial
            color={index % 2 === 0 ? "#138b42" : "#0d7137"}
            roughness={0.96}
          />
        </mesh>
      ))}
      {showTacticalZones
        ? Array.from({ length: 6 }, (_, index) => (
            <mesh
              key={`zone-${index}`}
              rotation={[-Math.PI / 2, 0, 0]}
              position={[-HALF_L + (PITCH_L / 6) * (index + 0.5), 0.03, 0]}
            >
              <planeGeometry args={[PITCH_L / 6, PITCH_W]} />
              <meshBasicMaterial
                color={index % 2 === 0 ? "#8ef0b4" : "#43c584"}
                transparent
                opacity={0.15}
              />
            </mesh>
          ))
        : null}
    </group>
  );
}

// A low, dark surrounding tier so the pitch reads as a stadium bowl without the
// weight of a modelled crowd.
function Stands() {
  const gap = 9;
  const height = 6;
  const depth = 16;
  const y = height / 2 - 1.2;
  const material = (
    <meshStandardMaterial color="#0c1f18" roughness={1} metalness={0} />
  );
  return (
    <group>
      <mesh position={[0, y, HALF_W + gap + depth / 2]}>
        <boxGeometry args={[PITCH_L + gap * 2 + depth * 2, height, depth]} />
        {material}
      </mesh>
      <mesh position={[0, y, -(HALF_W + gap + depth / 2)]}>
        <boxGeometry args={[PITCH_L + gap * 2 + depth * 2, height, depth]} />
        {material}
      </mesh>
      <mesh position={[HALF_L + gap + depth / 2, y, 0]}>
        <boxGeometry args={[depth, height, PITCH_W + gap * 2]} />
        {material}
      </mesh>
      <mesh position={[-(HALF_L + gap + depth / 2), y, 0]}>
        <boxGeometry args={[depth, height, PITCH_W + gap * 2]} />
        {material}
      </mesh>
    </group>
  );
}

const ARC_EVENTS = new Set([
  "shot",
  "goal",
  "save",
  "cross",
  "corner",
  "free_kick",
  "penalty",
  "clearance",
  "long_pass",
]);

function Scene({
  simulation,
  activeEvent,
  currentSecond,
  showNames,
  showTacticalZones,
  showTrails,
}: PitchProps) {
  const domain = useMemo(
    () => computeDomain(simulation.events),
    [simulation.events],
  );
  const project = useMemo(() => makeProjector(domain), [domain]);
  const tracks = useMemo(
    () => buildTracks(simulation.events, domain),
    [simulation.events, domain],
  );

  // Sample each player's cleaned track at the playback clock, and interpolate
  // the ball between the active event and the next so everything moves along a
  // smooth, continuous path. Positions still come only from engine snapshots.
  const frame = useMemo(() => {
    const events = simulation.events;
    const players: SampledPlayer[] = [];
    const grace = 3;
    for (const [playerId, track] of tracks) {
      const points = track.points;
      const first = points[0];
      const last = points[points.length - 1];
      if (!first || !last) continue;
      if (currentSecond < first.sec - 0.001) continue;
      if (currentSecond > last.sec + grace) continue;
      const sampled = sampleTrack(points, currentSecond);
      if (!sampled) continue;
      players.push({
        playerId,
        teamId: track.teamId,
        shirtNumber: track.shirtNumber,
        world: project(sampled),
      });
    }

    let ball: World | null = null;
    let arc = 0;
    if (activeEvent) {
      const index = events.indexOf(activeEvent);
      const current = events[index] ?? activeEvent;
      const next = index >= 0 ? events[index + 1] : undefined;
      const span = next
        ? Math.max(0.001, next.matchSecond - current.matchSecond)
        : 1;
      const t = next
        ? Math.min(1, Math.max(0, (currentSecond - current.matchSecond) / span))
        : 0;
      const rawBall = coordinateAt(
        current.ballStart ?? current.start,
        current.ballEnd ?? current.end,
        t,
      );
      ball = rawBall ? project(rawBall) : null;
      arc = ARC_EVENTS.has(current.eventType) ? 24 * t * (1 - t) : 0;
    }

    return { players, ball, arc };
  }, [simulation.events, tracks, activeEvent, currentSecond, project]);

  const { players, ball, arc } = frame;
  const teamKeys = Array.from(new Set(players.map((player) => player.teamId)));
  const teamAName = simulation.teamA?.name?.toLowerCase();
  const teamAId =
    teamKeys.find((key) => key.toLowerCase() === teamAName) ?? teamKeys[0];

  const trail = useMemo(() => {
    if (!showTrails || !activeEvent) return [];
    return simulation.events
      .filter((event) => event.matchSecond <= activeEvent.matchSecond)
      .slice(-8)
      .filter((event) => event.start && event.end)
      .map((event) => [project(event.start!), project(event.end!)] as const);
  }, [showTrails, activeEvent, simulation.events, project]);

  return (
    <>
      <color attach="background" args={[NIGHT]} />
      <fog attach="fog" args={[NIGHT, 130, 300]} />

      <hemisphereLight args={["#cdeeff", "#0a3a22", 0.55]} />
      <ambientLight intensity={0.45} />
      <directionalLight
        position={[46, 78, 34]}
        intensity={1.7}
        castShadow
        shadow-mapSize-width={2048}
        shadow-mapSize-height={2048}
        shadow-camera-left={-80}
        shadow-camera-right={80}
        shadow-camera-top={80}
        shadow-camera-bottom={-80}
        shadow-camera-near={1}
        shadow-camera-far={220}
        shadow-bias={-0.0004}
      />
      <directionalLight position={[-40, 40, -30]} intensity={0.35} />

      <Stands />
      <PitchGround showTacticalZones={showTacticalZones} />
      <PitchMarkings />

      {trail.map(([start, end], index) => (
        <LineSeg
          key={`trail-${index}`}
          a={start}
          b={end}
          width={0.35}
          color="#fde68a"
        />
      ))}

      {players.map((player) => (
        <Player
          key={player.playerId}
          target={player.world}
          color={player.teamId === teamAId ? TEAM_A : TEAM_B}
          selected={player.playerId === activeEvent?.actingPlayerId}
          number={String(player.shirtNumber)}
          showNames={showNames}
        />
      ))}

      {ball ? <Ball target={ball} lift={arc} /> : null}

      <OrbitControls
        makeDefault
        enablePan={false}
        enableDamping
        dampingFactor={0.08}
        minDistance={48}
        maxDistance={150}
        minPolarAngle={0.15}
        maxPolarAngle={Math.PI / 2.25}
        target={[0, 0, 0]}
      />
    </>
  );
}

interface PitchProps {
  simulation: DetailedSimulation;
  activeEvent: ReplayEvent | null;
  currentSecond: number;
  showNames: boolean;
  showTacticalZones: boolean;
  showTrails: boolean;
}

export function ThreePitch(props: PitchProps) {
  return (
    <div className="aspect-[25/16] w-full overflow-hidden rounded-xl bg-[#04150d] shadow-inner ring-1 ring-black/20">
      <Canvas
        shadows
        dpr={[1, 2]}
        gl={{ antialias: true }}
        camera={{ position: [0, 52, 84], fov: 40, near: 0.1, far: 600 }}
      >
        <Scene {...props} />
      </Canvas>
    </div>
  );
}
