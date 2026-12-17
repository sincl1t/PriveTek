const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {createContext, runInContext} = require('node:vm');

function fixture(animate = true) {
  const frames = new Map(), listeners = new Set();
  let next = 0, observer;
  const motion = {
    matches: animate,
    addEventListener: (_, fn) => listeners.add(fn),
    removeEventListener: (_, fn) => listeners.delete(fn)
  };
  class Observer {
    constructor(cb) { this.cb = cb; this.targets = new Set(); observer = this; }
    disconnect() { this.targets.clear(); }
    observe(el) { this.targets.add(el); }
    unobserve(el) { this.targets.delete(el); }
    reveal() {
      this.cb([...this.targets].map(target => ({target, intersectionRatio:1, isIntersecting:true})), this);
    }
  }
  const context = createContext({
    window:{matchMedia: () => motion, IntersectionObserver:Observer}, IntersectionObserver:Observer,
    requestAnimationFrame: fn => {frames.set(++next, fn); return next;},
    cancelAnimationFrame: key => frames.delete(key),
    document:{createElement:()=>({
      addEventListener(name,fn){ this[name]=fn; },
      remove(){ this.removed=true; }
    })}
  });
  for (const name of ['report-ui.js','account-home.js']) {
    runInContext(readFileSync(join(__dirname, '../../account_ui', name), 'utf8'), context);
  }
  const controller = context.createHomeMotion();
  function draw(score, job = 'first') {
    const number = {textContent:String(score ?? '—')};
    const ring = {
      dataset: score == null ? {} : {score:String(score)}, isConnected:true, classList:{add(){},remove(){}},
      style:{setProperty:(name,value)=>{ring.percent=value;}}, querySelector:()=>number,
      append: el => {ring.gain = el.textContent;ring.badge=el;}, number
    };
    const stage = {classList:new Set()};
    const view = {'.pulse-ring':ring, '.footprint-stage':stage, '.home-overview':{classList:new Set()}};
    controller.present({querySelector:selector=>view[selector]}, job);
    return {ring,stage};
  }
  return {
    controller,draw,frames,listeners,reveal:()=>observer?.reveal(),
    reduce(){ motion.matches=false; for(const fn of listeners)fn(); },
    tick(time){ for (const [id, fn] of [...frames]) {frames.delete(id);fn(time);} }
  };
}

test('score and prism wait for visibility and finish at the real score', () => {
  const f=fixture(), {ring,stage}=f.draw(53);
  assert.equal(f.frames.size,0);
  assert.equal(stage.classList.size,0);
  f.reveal();
  assert.ok(stage.classList.has('map-arrive'));
  assert.equal(ring.number.textContent,'0');
  f.tick(0); f.tick(250);
  assert.ok(+ring.number.textContent > 0 && +ring.number.textContent < 53);
  f.tick(1000);
  assert.equal(ring.percent,'53%');
  assert.equal(ring.number.textContent,'53');
  assert.equal(ring.gain,undefined);
  assert.equal(f.listeners.size,0);
});

test('same report changes start at last score, never show a gain on a decrease or a new job', () => {
  const f=fixture();
  f.draw(30); f.reveal(); f.tick(0); f.tick(1000);
  const same=f.draw(30); f.reveal();
  assert.equal(f.frames.size,0);
  assert.equal(same.stage.classList.size,0);
  const up=f.draw(36); f.reveal();
  assert.equal(up.ring.number.textContent,'30');
  assert.equal(up.ring.gain,'+6');
  up.ring.badge.animationcancel();
  assert.ok(up.ring.badge.removed);
  f.tick(0); f.tick(600);
  const down=f.draw(0); f.reveal();
  assert.equal(down.ring.gain,undefined);
  f.tick(0); f.tick(600);
  assert.equal(down.ring.percent,'0%');
  const other=f.draw(72,'second'); f.reveal();
  assert.equal(other.ring.gain,undefined);
  f.controller.reset();
  assert.equal(f.frames.size,0);
  assert.equal(f.listeners.size,0);
});

test('no rating stays blank; reduced motion is immediate even if switched mid-animation', () => {
  const f=fixture();
  const blank=f.draw(null); f.reveal();
  assert.equal(blank.ring.number.textContent,'—');
  assert.equal(f.frames.size,0);
  const rated=f.draw(75); f.reveal(); f.tick(0); f.reduce();
  assert.equal(rated.ring.percent,'75%');
  assert.equal(f.frames.size,0);
  const reduced=fixture(false), view=reduced.draw(80);
  reduced.reveal();
  assert.equal(view.ring.number.textContent,'80');
  assert.equal(view.stage.classList.size,0);
  assert.equal(reduced.frames.size,0);
});

test('orbit keeps all links attached and labels apart across changing speeds and widths',()=>{
  const context=createContext({});
  runInContext(readFileSync(join(__dirname,'../../account_ui/account-home.js'),'utf8'),context);
  // Measured mobile and desktop labels, plus narrow and three-digit count cases.
  for(const [width,height,nodeWidth,prismWidth] of [
    [286,235,83,41],[286,235,99,41],[356,235,95,50],[420,270,112,50],
    [456,235,144,75],[671,270,129,75]
  ]) {
    const size={width,height,nodeWidth,nodeHeight:46,prismWidth,prismHeight:prismWidth};
    const quadrants=new Set();
    for(let n=0;n<3600;n++) {
      const pose=context.footprintFrame(size,n/20,n/20);
      assert.ok(pose);
      const {points,lift}=pose;
      quadrants.add(Math.sign(points[0].x)+':'+Math.sign(points[0].y));
      for(const p of points) {
        assert.ok(Math.abs(p.x)+nodeWidth/2<=width/2-9);
        assert.ok(Math.abs(p.y)+23<=height/2-9);
        assert.ok(Math.abs(p.x)>=(nodeWidth+prismWidth)/2+5 ||
          Math.abs(p.y)>=(46+prismWidth)/2+15);
        assert.ok(Math.abs(p.length*Math.cos(p.angle)-p.x)<1e-6);
        assert.ok(Math.abs(lift+p.length*Math.sin(p.angle)-p.y)<1e-6);
        for(const q of points) if(p!==q) {
          assert.ok(Math.abs(p.x-q.x)>nodeWidth+3 || Math.abs(p.y-q.y)>49,
            'labels overlap on '+width+' at '+n/20);
        }
      }
    }
    assert.ok(quadrants.size>=4);
    const held=context.footprintFrame(size,5,8), moving=context.footprintFrame(size,5,9);
    assert.equal(held.points[1].y,moving.points[1].y);
    assert.notEqual(held.lift,moving.lift);
  }
  assert.equal(context.footprintFrame({width:200,height:200,nodeWidth:145,nodeHeight:46,prismWidth:75,prismHeight:72},0,0),null);
});
