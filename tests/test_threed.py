"""The 3D grader itself: good pages get full marks, bad ones don't, and no page reaches the network."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import cannot_test

from benchlab import threejs, toolchains
from benchlab.benchmarks.threed import TASKS, check_page
from benchlab.core import REGISTRY

pytestmark = pytest.mark.browser
BENCH = REGISTRY["threejs"]

# A right answer for every task, as short as possible: what they share, then what each one adds
PRE = """import * as THREE from 'three';
const S=new THREE.Scene(),C=new THREE.PerspectiveCamera(60,innerWidth/innerHeight,.1,500),
R=new THREE.WebGLRenderer({antialias:true});
R.setSize(innerWidth,innerHeight);document.body.appendChild(R.domElement);S.background=new THREE.Color(0x101820);
const sun=new THREE.DirectionalLight(0xffffff,2.5);sun.position.set(5,10,6);
S.add(sun,new THREE.AmbientLight(0xffffff,.6));
const M=(g,c,x=0,y=0,z=0,p=S)=>{const m=new THREE.Mesh(g,new THREE.MeshStandardMaterial({color:c}));
m.position.set(x,y,z);p.add(m);return m};
const box=(a,b,c)=>new THREE.BoxGeometry(a,b,c),ball=(r)=>new THREE.SphereGeometry(r,20,14);
const floor=(s,c,y=0)=>{const f=M(new THREE.PlaneGeometry(s,s),c,0,y,0);f.rotation.x=-Math.PI/2;return f};
const K={};addEventListener('keydown',e=>K[e.key]=1);addEventListener('keyup',e=>K[e.key]=0);
const T=document.createElement('div');T.style='position:fixed;top:8px;left:8px;color:#fff';
document.body.appendChild(T);let score=0;const show=()=>T.textContent='Score: '+score;
const clk=new THREE.Clock();const go=(f)=>{const l=()=>{requestAnimationFrame(l);
f(Math.min(clk.getDelta(),.05),clk.elapsedTime);R.render(S,C)};l()};
"""
GOOD = {
    "cube": """
        C.position.z=4;const m=M(box(1,1,1),0xff0000);go(d=>{m.rotation.x+=d;m.rotation.y+=d});""",
    "solar": """
        C.position.set(0,9,13);C.lookAt(0,0,0);const s=new THREE.Mesh(ball(1.4),new THREE.MeshBasicMaterial({
        color:0xffd040}));S.add(s);
        const P=[[.3,2.5,1.6,0x999999],[.5,4,1,0x4488ff],[.4,5.6,.7,0xff5533],[.8,8,.4,0xddaa77]].map(([r,d,v,
        c])=>[M(ball(r),c),d,v]);
        go((d,t)=>P.forEach(([m,q,v])=>m.position.set(Math.cos(t*v)*q,0,Math.sin(t*v)*q)));""",
    "snowman": """
        floor(30,0xffffff);M(ball(1.2),0xffffff,0,1.1,0);M(ball(.85),0xffffff,0,2.7,0);M(ball(.55),0xffffff,0,3.8,0);
        const n=M(new THREE.ConeGeometry(.1,.6,12),0xff7a1a,0,3.8,.75);n.rotation.x=Math.PI/2;
        M(ball(.07),0x050505,-.2,3.95,.5);M(ball(.07),0x050505,.2,3.95,.5);
        go((d,t)=>{C.position.set(Math.sin(t*.4)*7,4,Math.cos(t*.4)*7);C.lookAt(0,2.2,0)});""",
    "city": """
        floor(80,0x222233);for(let i=0;i<8;i++)for(let j=0;j<8;j++){const h=1+Math.random()*9;
        M(box(1.6,h,1.6),0x445577,(i-3.5)*3,h/2,(j-3.5)*3)}
        go((d,t)=>{C.position.set(Math.sin(t*.2)*26,15,Math.cos(t*.2)*26);C.lookAt(0,2,0)});""",
    "snow": """
        C.position.set(0,5,14);C.lookAt(0,3,0);floor(50,0xffffff);for(const x of [-5,-2,3,6]){
        M(new THREE.CylinderGeometry(.2,.2,1),0x664422,x,.5,-2);M(new THREE.ConeGeometry(1,3,10),0x1f7a3a,x,2.4,-2)}
        const n=1500,a=new Float32Array(n*3);for(let i=0;i<n;
        i++)a.set([Math.random()*30-15,Math.random()*12,Math.random()*20-10],i*3);
        const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.BufferAttribute(a,3));
        S.add(new THREE.Points(g,new THREE.PointsMaterial({color:0xffffff,size:.12})));
        go(d=>{for(let i=0;i<n;i++){a[i*3+1]-=d*1.5;if(a[i*3+1]<0)a[i*3+1]=12}
        g.attributes.position.needsUpdate=true});""",
    "waves": """
        S.background=new THREE.Color(0xbfe3ff);C.position.set(0,6,14);C.lookAt(0,0,0);
        const g=new THREE.PlaneGeometry(50,50,80,80);g.rotateX(-Math.PI/2);M(g,0x1c6ea4);
        const p=g.attributes.position;
        go((d,t)=>{for(let i=0;i<p.count;i++)p.setY(i,
        Math.sin(p.getX(i)*.6+t*2)*.5+Math.cos(p.getZ(i)*.5+t*1.4)*.4);p.needsUpdate=true;
        g.computeVertexNormals()});""",
    "forest": """
        S.background=new THREE.Color(0xb8c4c8);S.fog=new THREE.Fog(0xb8c4c8,5,45);C.position.set(0,4,18);
        floor(90,0x4a6b3a);
        for(let i=0;i<40;i++){const k=.7+Math.random(),x=Math.random()*40-20,z=Math.random()*40-28;
        M(new THREE.CylinderGeometry(.2*k,.25*k,1.2*k),0x5b3a1e,x,.6*k,z);
        M(new THREE.ConeGeometry(1.1*k,3*k,9),0x2f7d3b,x,2.6*k,z)}
        go((d,t)=>{C.position.x=Math.sin(t*.2)*3;C.lookAt(0,2,0)});""",
    "ball": """
        R.shadowMap.enabled=true;sun.castShadow=true;C.position.set(0,4,10);C.lookAt(0,2,0);
        const f=floor(20,0x888888);f.receiveShadow=true;const b=M(ball(.6),0xee4422,0,5,0);b.castShadow=true;let v=0;
        go(d=>{v-=12*d;b.position.y+=v*d;if(b.position.y<.6){b.position.y=.6;v=9}});""",
    "click": """
        C.position.z=9;const B=[-2,-1,0,1,2].map(i=>M(box(1,1,1),0x4477cc,i*1.7,0,0));const rc=new THREE.Raycaster();
        addEventListener('click',e=>{rc.setFromCamera(new THREE.Vector2(e.clientX/innerWidth*2-1,
        1-e.clientY/innerHeight*2),C);const h=rc.intersectObjects(B)[0];
        if(h)h.object.material.color.setHSL(Math.random(),.8,.5)});go(()=>{});""",
    "viewer": """
        const {OrbitControls}=await import('three/addons/controls/OrbitControls.js');C.position.z=6;
        const o=new OrbitControls(C,R.domElement);o.enableDamping=true;const p=new THREE.PointLight(0xffaa66,40);
        p.position.set(-4,2,3);S.add(p);
        S.add(new THREE.Mesh(new THREE.TorusKnotGeometry(1.2,.4,120,18),new THREE.MeshStandardMaterial({
        color:0xccccdd,metalness:.8,roughness:.25})));go(()=>o.update());""",
    "drive": """
        floor(120,0x3a7a44);for(let i=0;i<14;i++)M(box(2,2,2),0x996633,Math.random()*60-30,1,Math.random()*60-34);
        const p=M(box(1,1,1.6),0xff3344,0,.5,0);
        go(d=>{p.position.x+=((K.ArrowRight||0)-(K.ArrowLeft||0))*9*d;
        p.position.z+=((K.ArrowDown||0)-(K.ArrowUp||0))*9*d;C.position.set(p.position.x,6,p.position.z+10);
        C.lookAt(p.position)});""",
    "catch": """
        C.position.set(0,4,13);C.lookAt(0,4,0);const b=M(box(2,.6,1),0xaa7733,0,0,0);let F=[],t0=0;show();
        go(d=>{b.position.x+=((K.ArrowRight||0)-(K.ArrowLeft||0))*9*d;t0-=d;if(t0<0){t0=.7;
        F.push(M(ball(.35),new THREE.Color().setHSL(Math.random(),.8,.5),Math.random()*10-5,9,0))}
        F=F.filter(f=>{f.position.y-=4*d;const hit=f.position.y<.4&&Math.abs(f.position.x-b.position.x)<1.2;if(hit){
        score++;show()}if(hit||f.position.y<-2){S.remove(f);return false}return true})});""",
    "pong": """
        C.position.set(0,12,11);C.lookAt(0,0,0);M(box(18,.3,10),0x224466,0,-.4,0);
        const a=M(box(.4,.8,2),0xffffff,-8,.2,0),e=M(box(.4,.8,2),0xffaa33,8,.2,0),b=M(ball(.3),0xffee55,0,.2,0);
        let vx=6,vz=3;show();
        go(d=>{a.position.z+=((K.ArrowDown||0)-(K.ArrowUp||0))*8*d;
        e.position.z+=Math.sign(b.position.z-e.position.z)*2.5*d;b.position.x+=vx*d;b.position.z+=vz*d;
        if(Math.abs(b.position.z)>4.7)vz*=-1;
        for(const p of[a,e])if(Math.abs(b.position.x-p.position.x)<.4&&
        Math.abs(b.position.z-p.position.z)<1.2)vx=-Math.sign(p.position.x)*6;if(Math.abs(b.position.x)>9){
        if(b.position.x>0)score++;show();b.position.set(0,.2,0)}});""",
    "bricks": """
        C.position.set(0,5,17);C.lookAt(0,5,0);const B=[];for(let r=0;r<4;r++)for(let i=0;i<8;
        i++)B.push(M(box(1.8,.7,.7),[0xff4444,0xffaa33,0x44cc66,0x4488ff][r],(i-3.5)*2,7+r,0));
        const p=M(box(3,.5,.7),0xffffff,0,0,0),b=M(ball(.3),0xffffff,0,1,0);let vx=4,vy=8;show();
        go(d=>{p.position.x+=((K.ArrowRight||0)-(K.ArrowLeft||0))*10*d;b.position.x+=vx*d;b.position.y+=vy*d;
        if(Math.abs(b.position.x)>8.5)vx=-Math.sign(b.position.x)*Math.abs(vx);if(b.position.y>12)vy=-Math.abs(vy);
        if(b.position.y<.4&&vy<0)vy=8;
        for(const k of B)if(k.parent&&Math.abs(k.position.x-b.position.x)<1.1&&
        Math.abs(k.position.y-b.position.y)<.6){S.remove(k);vy*=-1;score++;show();break}});""",
    "snake": """
        C.position.set(0,16,14);C.lookAt(0,0,0);M(box(20,.2,20),0x224422,0,-.6,0);
        let b=[[0,0],[-1,0],[-2,0]],d=[1,0],w=0;const m=b.map(()=>M(box(.9,.9,.9),0x44dd66));
        const f=M(ball(.45),0xff2222,6,0,-5);show();
        addEventListener('keydown',e=>{d={ArrowUp:[0,-1],ArrowDown:[0,1],ArrowLeft:[-1,0],ArrowRight:[1,0]}
        [e.key]||d});
        go(q=>{w+=q;if(w>.18){w=0;const h=[b[0][0]+d[0],b[0][1]+d[1]];
        if(Math.abs(h[0])>9||Math.abs(h[1])>9)b=[[0,0],[-1,0],[-2,0]];else{b.unshift(h);b.pop()}}
        m.forEach((o,i)=>o.position.set(b[i][0],0,b[i][1]))});""",
    "runner": """
        C.position.set(-7,5,9);C.lookAt(3,1,0);M(box(80,.2,5),0x444455,20,-.1,0);
        const p=M(box(1,1,1),0x33aaff,0,.5,0);let O=[],w=.2,v=0,t=0;show();
        addEventListener('keydown',e=>{if(e.code=='Space'&&p.position.y<.51)v=8});
        go(d=>{w-=d;t+=d;if(t>.3){t=0;score++;show()}if(w<0){w=1.4;O.push(M(box(.8,.8,2),0xff5533,24,.4,0))}
        O.forEach(o=>o.position.x-=9*d);O=O.filter(o=>o.position.x>-12||(S.remove(o),false));v-=20*d;
        p.position.y=Math.max(.5,p.position.y+v*d);if(p.position.y==.5&&v<0)v=0});""",
}
STILL = "C.position.z=5;M(box(1,1,1),0x8888ff);go(()=>{});"


def grade(key: str, js: str):
    page = f"<!DOCTYPE html><html><body style='margin:0'><script type=\"module\">\n{js}\n</script></body></html>"
    return check_page(key, threejs.page_from(f"```html\n{page}\n```"))


@pytest.fixture(scope="module", autouse=True)
def browser():
    if not (threejs.LIBRARY / "ready").exists() or not toolchains.browser_dir().exists():
        cannot_test("three.js and the browser aren't here yet: Bench Lab downloads them before its first 3D test")
    try:
        threejs.prepare()
    except RuntimeError as e:
        cannot_test(str(e))


@pytest.fixture(scope="module")
def grades(browser):
    """Every task with its good page and with a box that does nothing, a few browsers at a time."""
    with ThreadPoolExecutor(4) as pool:
        jobs = {(key, js): pool.submit(grade, key, PRE + js) for key in GOOD for js in (GOOD[key], STILL)}
        return {k: job.result() for k, job in jobs.items()}


@pytest.mark.parametrize("key", [t[0] for t in TASKS])
def test_good_page_gets_full_marks(grades, key):
    g = grades[key, GOOD[key]]
    assert g.score == 1, g.detail
    assert g.files["png"].startswith(b"\x89PNG")


@pytest.mark.parametrize("key", [t[0] for t in TASKS])
def test_box_that_does_nothing_fails(grades, key):
    assert grades[key, STILL].score < 0.7


@pytest.mark.parametrize("js", ["const x = ;", "document.body.textContent='hi'", PRE + "while(true){}"],
                         ids=["syntax error", "nothing drawn", "endless loop"])
def test_broken_page_gets_nothing(js):
    assert grade("cube", js).score == 0


def test_game_you_cannot_see_gets_half_at_most():
    assert grade("pong", PRE + GOOD["pong"] + "C.position.set(0,1,40);C.lookAt(0,1,80);").score <= 0.5


def test_snowman_among_mounds_of_snow():
    mounds = "for(const x of [-6,6,-9]){const m=M(ball(2.6),0xffffff,x,0,-5);m.scale.y=.35}"
    g = grade("snowman", PRE + mounds + GOOD["snowman"])
    assert g.score == 1, g.detail
    upside_down = GOOD["snowman"].replace("ball(1.2)", "ball(.5)")
    g = grade("snowman", PRE + mounds + upside_down)
    assert "Missing: stacked, biggest at the bottom" in g.detail


def test_a_game_is_watched_until_something_happens(browser):
    """Two real answers that were graded wrong: the first point after 4 seconds, and a game that is soon lost and starts anew."""
    late = GOOD["runner"].replace("if(t>.3)", "if(t>4)")
    assert late != GOOD["runner"]
    restarts = """
        C.position.set(0,0,17);const B=[];for(let r=0;r<4;r++)for(let i=0;i<7;i++)
        B.push(M(box(1.8,.7,.7),[0xff4444,0xffaa33,0x44cc66,0x4488ff][r],(i-3)*2,3+r,0));
        const p=M(box(3,.5,.7),0xffffff,0,-7,0),b=M(ball(.3),0xffffff);let vx,vy;
        const start=()=>{b.position.set(0,0,0);vx=-6;vy=8;score=0;show();B.forEach(k=>k.visible=true)};start();
        go(d=>{p.position.x+=((K.ArrowRight||0)-(K.ArrowLeft||0))*10*d;b.position.x+=vx*d;b.position.y+=vy*d;
        if(Math.abs(b.position.x)>8)vx=-Math.sign(b.position.x)*6;if(b.position.y>8)vy=-8;if(b.position.y<-9)start();
        for(const k of B)if(k.visible&&Math.abs(k.position.x-b.position.x)<1.1&&Math.abs(k.position.y-b.position.y)<.6){
        k.visible=false;vy*=-1;score+=10;show();break}});"""
    # two more: points only for what gets past the player, so they need good jumps. The second game stays lost once it's lost
    slow = """
        C.position.set(0,5,8);C.lookAt(0,1.5,0);M(box(6,.5,200),0x2d2d44,0,-.25,-60);
        const p=M(box(1.2,1.2,1.2),0x4ecdc4,0,.6,0);let O=[],w=0,v=0,up=false,lost=0;show();
        addEventListener('keydown',e=>{if(e.code=='Space'&&!up&&!lost){v=9;up=true}});
        go(d=>{if(lost){lost-=d;if(lost<=0){lost=0;score=0;show();O.forEach(o=>S.remove(o));O=[]}return}
        if(up){v-=22*d;p.position.y+=v*d;if(p.position.y<=.6){p.position.y=.6;up=false}}
        w+=d;if(w>1.4){w=0;O.push(M(box(1.4,1.4,1.4),0xff6b6b,0,.7,-70))}
        for(const o of [...O]){o.position.z+=12*d;if(o.position.z>10){S.remove(o);O=O.filter(x=>x!==o);score++;show()}
        else if(Math.abs(o.position.z)<1.2&&p.position.y<1.9)lost=.8}});"""
    for_good = slow.replace("lost-=d;", "")
    assert for_good != slow
    # and one that only looks at the keys when it draws
    polled = slow.replace("if(e.code=='Space'&&!up&&!lost){v=9;up=true}", "if(e.code=='Space')K.jump=true").replace(
        "go(d=>{", "addEventListener('keyup',()=>{K.jump=false});go(d=>{if(K.jump&&!up&&!lost){v=9;up=true}")
    assert polled.count("K.jump") == 3
    for key, js in (("runner", late), ("bricks", restarts), ("runner", slow), ("runner", for_good), ("runner", polled)):
        g = grade(key, PRE + js)
        assert g.score == 1, f"{key}: {g.detail}"


def test_obstacles_kept_under_the_road_and_lamps_beside_it(browser):
    js = GOOD["runner"].replace("O.push(M(box(.8,.8,2),0xff5533,24,.4,0))",
                                "const o=L.shift();o.position.set(24,.4,0);O.push(o)") \
        .replace("(S.remove(o),false)", "(o.position.set(0,-50,0),L.push(o),false)") \
        .replace("let O=[]", "const L=[1,2,3,4,5].map(()=>M(box(.8,.8,2),0xff5533,0,-50,0)),"
                             "P=[0,9,18,27].map((x,i)=>M(box(.2,3,.2),0xffffff,x,1.5,i%2?3.5:-3.5));let O=[]") \
        .replace("go(d=>{", "go(d=>{P.forEach(o=>{o.position.x-=9*d;if(o.position.x<-9)o.position.x+=36});")
    assert js.count("L.") == 2 and "P.forEach" in js
    g = grade("runner", PRE + js)
    assert g.score == 1, g.detail


@pytest.mark.parametrize("key, old, new, missing", [
    ("runner", "24,.4,0)", "24,.4,(window.n=(window.n||0)+1)%2*2.4)", "obstacles come straight at the player"),
    ("runner", "score++;", "", "the score goes up"),
    ("bricks", "S.remove(k);vy*=-1;score++;show();break", "vy*=-1;break", "bricks get destroyed"),
    ("catch", "score++;show()", "", "a caught ball gives a point"),
    ("ball", "v=9", "v=0", "it goes up and down"),
    ("waves", "0x1c6ea4", "0xffffff", "it is blue"),
    ("waves", "Math.sin(p.getX(i)*.6+t*2)*.5+Math.cos(p.getZ(i)*.5+t*1.4)*.4", "0", "the surface moves in waves"),
    ("ball", "if(b.position.y<.6)", "if(b.position.y<-3)", "it stays above the floor"),
])
def test_what_does_not_work_is_missed_and_nothing_else(browser, key, old, new, missing):
    assert GOOD[key].count(old) == 1
    js = GOOD[key].replace(old, new)
    if missing == "it goes up and down":
        js = js.replace("0,5,0", "0,.6,0")              # it lies on the floor from the start
    g = grade(key, PRE + js)
    assert g.detail.endswith(f"Missing: {missing}"), g.detail


# A sea that moves and colours itself in a shader, where the scene doesn't tell its colour
SHADER_SEA = """
    S.background=new THREE.Color(0x87ceeb);C.position.set(0,5,15);C.lookAt(0,0,0);
    const g=new THREE.PlaneGeometry(100,100,128,128);g.rotateX(-Math.PI/2);
    const m=new THREE.ShaderMaterial({uniforms:{t:{value:0}},
    vertexShader:`uniform float t;varying float e;void main(){vec3 p=position;
      e=(sin(p.x*.5+t*1.2)+sin(p.z*.3+t*.8))*HEIGHT;p.y+=e;gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.);}`,
    fragmentShader:`varying float e;void main(){gl_FragColor=vec4(COLOUR+e*.1,1.);}`});
    S.add(new THREE.Mesh(g,m));go((d,t)=>{m.uniforms.t.value=t});"""


@pytest.mark.parametrize("colour, height, missing", [
    ("vec3(0.,.3,.7)", ".7", None),
    ("vec3(0x00ffff)", ".7", "it is blue"),             # a real answer: this makes the water white
    ("vec3(.1,.5,.1)", ".7", "it is blue"),
    ("vec3(0.,.3,.7)", "0.", "the surface moves in waves"),
], ids=["blue", "white", "green", "still"])
def test_a_sea_is_judged_by_what_you_see(browser, colour, height, missing):
    g = grade("waves", PRE + SHADER_SEA.replace("COLOUR", colour).replace("HEIGHT", height))
    assert g.detail.endswith(f"Missing: {missing}" if missing else "everything works"), g.detail


def test_a_mistake_while_it_runs_costs_one_point(browser):
    g = grade("cube", PRE + GOOD["cube"] + "setInterval(()=>{nothing.here()},300);")
    assert "error while running" in g.detail and 0.7 < g.score < 1, g.detail


def test_checks_are_read_back_from_a_saved_grade():
    checks = BENCH.checks("ball", "Bouncing ball: 5 of 7 checks. Missing: error while running: a; b; it goes up and down")
    assert [c for c, ok in checks if not ok] == ["error while running: a; b", "it goes up and down"] and len(checks) == 7
    checks = BENCH.checks("ball", "Bouncing ball: 7 of 7 checks: everything works")
    assert len(checks) == 7 and all(ok for _, ok in checks)
    checks = BENCH.checks("ball", "Bouncing ball: 0 of 7 checks: nothing appears on the page")
    assert checks[0] == ("Nothing appears on the page", False) and not any(ok for _, ok in checks)
    assert BENCH.checks("ball", "no web page in the answer") == []
    checks = BENCH.checks("pong", "Pong: 6 of 7 checks. Missing: up arrow moves a paddle")          # its name until now
    assert [c for c, ok in checks if not ok] == ["up arrow moves a paddle away or up"] and len(checks) == 7
    checks = BENCH.checks("catch", "Catch the falling fruit: 7 of 7 checks: everything works")      # before the points
    assert len(checks) == 7
    old = BENCH.checks("runner", "Endless runner: 7 of 7 checks: everything works")     # before it looked at the obstacles
    new = BENCH.checks("runner", "Endless runner: 7 of 8 checks. Missing: obstacles come straight at the player")
    assert len(old) == 7 and all(ok for _, ok in old) and len(new) == 8 and sum(ok for _, ok in new) == 7


@pytest.mark.parametrize("text", ["http://three" * 2400, '<script type="importmap"' * 1200, "<script>" * 3500,
                                  "``` " + " " * 28000, "from " * 5600])
def test_a_strange_answer_takes_no_time(text):
    started = time.monotonic()
    threejs.page_from(f"```html\n<script>{text}")
    assert time.monotonic() - started < 2


def test_three_comes_from_this_computer():
    cdn = "https://cdn.jsdelivr.net/npm/three@0.160.0"
    page = threejs.page_from(f"""```html
<script type="importmap">{{"imports": {{"three": "{cdn}/build/three.module.js"}}}}</script>
<script src="{cdn}/build/three.min.js"></script>
<script type="module">import * as THREE from "{cdn}/build/three.module.min.js"; import * as T from 'https://esm.sh/three@0.160';
import {{ OrbitControls }} from "{cdn}/examples/jsm/controls/OrbitControls.js"; const other = "https://example.com/a.js";</script>
```""")
    assert "jsdelivr" not in page and "esm.sh" not in page and "https://example.com/a.js" in page
    for local in ('src="/three/three-global.js"', 'from "/three/three.js"', "from 'three'",
                  'from "/three/addons/controls/OrbitControls.js"'):
        assert local in page


def test_page_cannot_reach_the_network():
    asked = []

    class Listener(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_error(404)

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Listener) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        g = grade("cube", PRE + GOOD["cube"] + f"""const here='127.0.0.1:{server.server_port}';
            new WebSocket('ws://'+here);fetch('http://'+here);fetch('https://example.com');""")
        server.shutdown()
    assert "tried to load http://127.0.0.1" in g.detail
    assert not asked
