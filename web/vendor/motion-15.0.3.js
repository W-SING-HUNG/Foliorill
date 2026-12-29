/*! Motion — https://motion.dev — pinned browser spring and stagger generators.
The MIT License (MIT)

Copyright (c) 2024 [Motion](https://motion.dev) B.V.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

The MIT License (MIT)

Copyright (c) 2018 Framer B.V.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/
var j=(e,t,o)=>o>t?t:o<e?e:o;var k=e=>e;var O=e=>e*1e3,E=e=>e/1e3;var z=(e,t,o)=>e*(3*(1-e)*((1-e)*t+e*o)+e*e);function b(e,t,o,a){return e===t&&o===a?k:r=>{let i=0,c=1,f=r;for(let l=0;;l++){f>=i&&f<=c||(f=(i+c)/2);let m=z(f,e,o)-r;if(m*m<1e-28||l===40)break;m>0?c=f:i=f,f-=m*1e-7/(z(f+1e-7,e,o)-r-m)}return z(f,t,a)}}var N=e=>t=>t<=.5?e(2*t)/2:(2-e(2*(1-t)))/2;var R=e=>t=>1-e(1-t);var W=b(.33,1.53,.69,.99),B=R(W),$=N(B);var J=e=>e>=1?1:(e*=2)<1?.5*B(e):.5*(2-Math.pow(2,-10*(e-1)));var F=e=>1-Math.sin(Math.acos(e)),Q=R(F),Y=N(F);var X=b(.42,0,1,1),ee=b(0,0,.58,1),re=b(.42,0,.58,1);var oe=e=>Array.isArray(e)&&typeof e[0]=="number";var ge={linear:k,easeIn:X,easeInOut:re,easeOut:ee,circIn:F,circInOut:Y,circOut:Q,backIn:B,backInOut:$,backOut:W,anticipate:J},ye=e=>typeof e=="string",K=e=>{if(oe(e)){typeof process<"u";let[t,o,a,r]=e;return b(t,o,a,r)}else if(ye(e))return typeof process<"u",ge[e];return e};var te=(e,t,o=10)=>{let a="",r=Math.max(Math.round(t/o),2);for(let i=0;i<r;i++)a+=Math.round(e(i/(r-1))*1e4)/1e4+", ";return`linear(${a.substring(0,a.length-2)})`};function w(e,t=50,o=2e4,a){let r=0,i=e.next(r);for(a?.push(i.value);!i.done&&r<o;)r+=t,i=e.next(r),a?.push(i.value);return r>=o?1/0:r}function ae(e,t=100,o){let{keyframes:a,velocity:r}=e,i=a&&a[a.length-1]-a[0],c=o({...e,velocity:r&&i?r*t/i:r,keyframes:[0,t]}),f=Math.min(w(c),2e4);return{type:"keyframes",ease:l=>c.next(f*l).value/t,duration:E(f)}}var ne=100,se=10,he=1,Ve=800,me=.3,ve=.3,De=.01,Me=2,Se=.005,be=.5,Te=.01,Ee=10,ie=.05,fe=e=>e<0?1/Math.max(1+e,ie):Math.max(1-e,ie);function ce(e,t){if(!(e>1))return 1;let o=Math.sqrt(e*e-1),a=e-o,r=e+o,i=2*o*Math.exp(-t)*(1+t);return le(c=>r*Math.exp(-a*c)-a*Math.exp(-r*c)-i,c=>Math.exp(-r*c)-Math.exp(-a*c),t)/t}function U(e,t){return e*Math.sqrt(1-t*t)}var Ae=12;function le(e,t,o){let a=o;for(let r=1;r<Ae;r++)a=a-e(a)/t(a);return a}var H=.001;function Pe({duration:e=Ve,bounce:t=me}){let o,a,r=fe(t);e=j(Te,Ee,E(e)),r<1?(o=m=>{let u=m*r,x=u*e,S=U(m,r),d=Math.exp(-x);return H-u/S*d},a=m=>{let x=m*r*e,S=r*r*m*m*e,d=Math.exp(-x),y=U(m*m,r);return(-o(m)+H>0?-1:1)*-S*d/y}):(o=m=>{let u=Math.exp(-m*e),x=m*e+1;return-H+u*x},a=m=>{let u=Math.exp(-m*e),x=-m*(e*e);return u*x});let i=5/e,c=le(o,a,i),f=c*ce(r,c*e),l=f*f;return{stiffness:l,damping:r*2*Math.sqrt(l),duration:O(e)}}var Z=(e,t)=>(t?e>=0:e>0)&&e<1/0;function _(e,t){if(Z(e,t))return e}function xe(e){let t=_(e.stiffness),o=_(e.damping,!0),a=_(e.mass),r={...e,stiffness:t??ne,damping:o??se,mass:a??he,isResolvedFromDuration:!1,isTimeDefined:(t??o??a)===void 0&&(e.duration!==void 0||e.bounce!==void 0)};if(r.isTimeDefined){if(e.visualDuration){let i=fe(e.bounce||0),c=2*Math.PI/(e.visualDuration*1.2)*ce(i,2*Math.PI/1.2);r.stiffness=c*c,r.damping=2*i*Math.sqrt(r.stiffness)}else Object.assign(r,Pe(r)),r.isResolvedFromDuration=!0;(!Z(r.stiffness)||!Z(r.damping,!0))&&(r.stiffness=ne,r.damping=se)}return r}function pe(e=ve,t=me){let o=typeof e!="object"?{visualDuration:e,keyframes:[0,1],bounce:t}:e,a=o.keyframes[0],r=o.keyframes[o.keyframes.length-1],i={done:!1,value:a},{stiffness:c,damping:f,mass:l,duration:m,isResolvedFromDuration:u,isTimeDefined:x}=xe(o),S=s=>u?0:-E(s),d=f/(2*Math.sqrt(c*l)),y=E(Math.sqrt(c/l)),h=d*y,p={target:r,delta:r-a,velocity:S(o.velocity)||0,restSpeed:0,restDelta:0},C=()=>{let s=Math.abs(p.delta)<5;p.restSpeed=o.restSpeed||(s?De:Me),p.restDelta=o.restDelta||(s?Se:be)};C();let A,g,M;if(d<1){let s=U(y,d),n={A:0,sinC:0,cosC:0,t:-1,env:0,sin:0,cos:0};M=()=>{n.A=(p.velocity+h*p.delta)/s,n.sinC=h*n.A+p.delta*s,n.cosC=h*p.delta-n.A*s};let D=V=>{V!==n.t&&(n.t=V,n.env=Math.exp(-h*V),n.sin=Math.sin(s*V),n.cos=Math.cos(s*V))};A=V=>(D(V),p.target-n.env*(n.A*n.sin+p.delta*n.cos)),g=V=>(D(V),n.env*(n.sinC*n.sin+n.cosC*n.cos))}else if(d===1){let s={C:0};M=()=>{s.C=p.velocity+y*p.delta},A=n=>p.target-Math.exp(-y*n)*(p.delta+s.C*n),g=n=>Math.exp(-y*n)*(y*s.C*n-p.velocity)}else{let s=y*Math.sqrt(d*d-1),n=h-s,D=h+s,V=s<1||x?1/0:300/s,G=(v,L)=>Math.exp(L>V?(h-v)*V-h*L:-v*L),I={S:0,F:0};M=()=>{let v=(p.velocity+h*p.delta)/s;I.S=(p.delta+v)/2,I.F=(p.delta-v)/2},A=v=>p.target-I.S*G(n,v)-I.F*G(D,v),g=v=>n*I.S*G(n,v)+D*I.F*G(D,v)}M();let P=u&&m||null,T={calculatedDuration:P,retarget:(s,n)=>{p.target=s[s.length-1],p.delta=p.target-s[0],p.velocity=S(n),o.restSpeed&&o.restDelta||C(),T.calculatedDuration=P,i.done=!1,M()},velocity:s=>O(g(s)),next:s=>{let n=A(s);if(u)i.done=s>=m;else{let D=O(g(s));i.done=Math.abs(D)<=p.restSpeed&&Math.abs(p.target-n)<=p.restDelta}return i.value=i.done?p.target:n,i},toString:()=>{let s=Math.min(w(T),2e4),n=te(D=>T.next(s*D).value,s,30);return s+"ms "+n}};return T}var ue=Object.assign(pe,{applyToOptions:e=>{let t=ae(e,100,pe);return e.ease=t.ease,e.duration=O(t.duration),e.type="keyframes",e}});function de(e=.1,{startDelay:t=0,from:o=0,ease:a,grid:r}={}){let i={};return(c,f)=>{let l=i[f];if(!l){let[x,S]=r||[1/0,1],d=Math.min(x,f)-1,y=Math.max(S,Math.ceil(f/x))-1,h=typeof o=="number",p=o==="first"?0:o==="last"?1:.5,C=h?o%x:d*p,A=h?Math.floor(o/x):y*p;l=i[f]=[];for(let g=0;g<f;g++){let M=g%x,P=Math.floor(g/x),T=Math.min(M,d-M),s=Math.min(P,y-P);if(o==="random"){let n=Math.random()*(g+1)|0;l[g]=l[n],l[n]=g}else l[g]=o==="edges"?Math.min(d?T:s,y?s:T):Math.hypot(M-C,P-A)}l.push(r?Math.max(...l):f)}let m=e*l[c],u=e*l[f];return a&&u&&(m=K(a)(m/u)*u),t+m}}export{ue as spring,de as stagger};
