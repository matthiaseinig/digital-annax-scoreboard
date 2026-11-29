"""v5.5 Pruefung Bodenplatte: Quick FE estimate (Mindlin Q4, orthotropic equivalent sections) for the 2.5 mm PLA bottom plate under the steel weights."""
import numpy as np, sys
E=3500.0; NU=0.36; G=E/(2*(1+NU)); KAP=5/6; g=9.81; RHO=7.85e-6
H=4.0
POCKETS=True
def sec(layers):  # layers (z0,z1,f) -> (I per unit width, A per unit width)
    A=sum(f*(z1-z0) for z0,z1,f in layers)
    if A<=0: return 1e-9,1e-6
    zc=sum(f*(z1*z1-z0*z0)/2 for z0,z1,f in layers)/A
    I=sum(f*(z1**3-z0**3)/3 for z0,z1,f in layers)-A*zc*zc
    return I,A
def build(ribs=(), screws=True, foot_only=False):
    xs=np.arange(-104,104+1e-9,H); ys=np.arange(29,165+1e-9,H)
    nx,ny=len(xs),len(ys); N=nx*ny; ndof=3*N+3
    nid=lambda i,j:j*nx+i
    K=np.zeros((ndof,ndof)); F=np.zeros(ndof)
    gp=[-1/np.sqrt(3),1/np.sqrt(3)]
    for j in range(ny-1):
      for i in range(nx-1):
        xc=(xs[i]+xs[i+1])/2; yc=(ys[j]+ys[j+1])/2; ax=abs(xc)
        # default plate
        Lx=[(2.5,5.0,1.0)]; Ly=[(2.5,5.0,1.0)]
        # central hump zone |x|<9.2, y 31..163.6 (channels x 0.8..7.2 only slab z 7.4..8.8, pit y<44 open)
        if ax<9.2 and yc>31:
            pit = yc<44
            lay=[(2.5,8.8,5.6/18.4)] + ([] if pit else [(7.4,8.8,12.8/18.4)])
            Ly=lay; Lx=[(2.5,5.0,5.6/18.4)] if pit else [(7.4,8.8,1.0)]
        # side humps x 65..75, y 48.5..106.2
        if 65<=ax<=75 and 48.5<=yc<=106.2: Lx=Ly=[(2.5,8.8,1.0)]
        # plate wall y 105..106.2, 30.5 tall, 1.2 of the 4 mm element
        if abs(yc-107)<1e-6 and ax<103.3: Lx=[(2.5,5.0,1.0),(5.0,33.0,1.2/H)]
        extra=[r for r in ribs if r[0]<=xc<=r[1] and r[2]<=yc<=r[3]]
        for r in extra:
            # r=(x0,x1,y0,y1,dir,w,h,pitch): rib along dir, width w, height h above plate (z 5..5+h), pitch (element fraction w/pitch)
            f=r[5]/r[7]
            if r[4]=='y': Ly=Ly+[(5.0,5.0+r[6],f)]
            else: Lx=Lx+[(5.0,5.0+r[6],f)]
        if POCKETS:
            # corner pocket U-walls (1.2 thick, 32 tall above plate): inner wall x 70.8..72 (y 115..153.4), front y 115..116.2, rear y 152.2..153.4 (x 70.8..102.3)
            if 70.8-1e-6<=ax<=102.3 and 115<=yc<=153.4:
                if 70<=ax<=72: Ly=Ly+[(5.0,37.0,1.2/H)]
                if 115<=yc<=117: Lx=Lx+[(5.0,37.0,1.2/H)]
                if 151<=yc<=153.4: Lx=Lx+[(5.0,37.0,1.2/H)]
        Ix,Ax=sec(Lx); Iy,Ay=sec(Ly)
        Dx=E*Ix/(1-NU**2); Dy=E*Iy/(1-NU**2); Dxy=min(Dx,Dy)*(1-NU)/2
        Db=np.array([[Dx,NU*np.sqrt(Dx*Dy),0],[NU*np.sqrt(Dx*Dy),Dy,0],[0,0,Dxy]])
        ts=min(Ax,Ay); Ds=KAP*G*ts*np.eye(2)
        ids=[nid(i,j),nid(i+1,j),nid(i+1,j+1),nid(i,j+1)]
        ex=np.array([xs[i],xs[i+1],xs[i+1],xs[i]]); ey=np.array([ys[j],ys[j],ys[j+1],ys[j+1]])
        a=H/2; b=H/2
        def shp(xi,eta):
            N_=0.25*np.array([(1-xi)*(1-eta),(1+xi)*(1-eta),(1+xi)*(1+eta),(1-xi)*(1+eta)])
            dxi=0.25*np.array([-(1-eta),(1-eta),(1+eta),-(1+eta)])/a
            dyi=0.25*np.array([-(1-xi),-(1+xi),(1+xi),(1-xi)])/b
            return N_,dxi,dyi
        ke=np.zeros((12,12))
        for xi in gp:
          for eta in gp:
            N_,dx,dy=shp(xi,eta); B=np.zeros((3,12))
            for n in range(4):
                B[0,3*n+1]=dx[n]; B[1,3*n+2]=dy[n]; B[2,3*n+1]=dy[n]; B[2,3*n+2]=dx[n]
            ke+=B.T@Db@B*a*b
        N_,dx,dy=shp(0,0); Bs=np.zeros((2,12))
        for n in range(4):
            Bs[0,3*n]=dx[n]; Bs[0,3*n+1]=N_[n]; Bs[1,3*n]=dy[n]; Bs[1,3*n+2]=N_[n]
        ke+=Bs.T@Ds@Bs*4*a*b
        dofs=np.array([[3*n,3*n+1,3*n+2] for n in ids]).ravel()
        K[np.ix_(dofs,dofs)]+=ke
    def nearest(x,y): return nid(int(round((x-xs[0])/H)),int(round((y-ys[0])/H)))
    def load_rect(x0,x1,y0,y1,Ftot):
        nodes=[nid(i,j) for j in range(ny) for i in range(nx) if x0-1e-9<=xs[i]<=x1+1e-9 and y0-1e-9<=ys[j]<=y1+1e-9]
        for n in nodes: F[3*n]+=Ftot/len(nodes)
    # loads: stack on humps (centre |x|<35, sides 35..100), blocks on footprints
    m_stack=3*50*8*200*RHO; m_blk=3*30*10*34*RHO
    P=m_stack*g
    load_rect(-9.2,9.2,54.4,104.4,P*70/200); 
    for s in (-1,1): load_rect(min(s*65,s*75),max(s*65,s*75),54.4,104.4,P*65/200)
    for s in (-1,1): load_rect(min(s*72.2,s*102.2),max(s*72.2,s*102.2),117.2,151.2,m_blk*g)
    # supports: 4 feet r 6.5
    fixed=[]
    for fx in (-96,96):
        for fy in (32,156.4):
            for j in range(ny):
                for i in range(nx):
                    if (xs[i]-fx)**2+(ys[j]-fy)**2<=6.5**2: fixed.append(3*nid(i,j))
    if screws:
        scr=[(-96,38),(96,38),(-45,40),(45,40),(-96,110.6),(96,110.6),(-84,162.4),(84,162.4)]
        ks=1e6
        for (sx,sy) in scr:
            n=nearest(sx,sy); d=3*n; t=3*N
            v=np.zeros(ndof); v[d]=1; v[t]=-1; v[t+1]=-sx; v[t+2]=-sy
            K+=ks*np.outer(v,v)
    else:
        for k in range(3*N,3*N+3): K[k,k]+=1.0   # unused plane dofs
    fixed+= []
    free=np.array(sorted(set(range(ndof))-set(fixed)))
    w=np.zeros(ndof)
    w[free]=np.linalg.solve(K[np.ix_(free,free)],F[free])
    W=w[0:3*N:3].reshape(ny,nx)
    return xs,ys,W,P,m_blk*g
def front_ribs(h=3.0, ys_=(34,)):
    return [((18,88) if sx>0 else (-88,-18)) + (y-1, y+1, 'x', 2, h, 4) for sx in (-1,1) for y in ys_]
if __name__=="__main__":
    cases=(("ohne Rippen", []), ("Rippen quer y 34 (x +-18..88, 2 x 3)", front_ribs()), ("Rippen quer y 34 + 44", front_ribs(3.0,(34,44))))
    for rn,rb in cases:
        for name,scr in (("A Platte nur auf den 4 Fuessen (Huelle nicht angesetzt)",False),("B Platte mit 8 Schrauben an der starren Huelle",True)):
            xs,ys,W,P,Pb=build(ribs=rb,screws=scr)
            j,i=np.unravel_index(W.argmax(),W.shape)
            print(f"{rn} | {name}: max Durchbiegung {W.max():.3f} mm bei x {xs[i]:.0f} y {ys[j]:.0f}")
    print(f"Last: Streifen {P:.1f} N (auf Mittel- und Seitenbuckeln), Eckbloecke 2 x {Pb:.2f} N (auf ihrem Sockel); E 3500 MPa, nu 0.36, Netz 4 mm")
