/* (u) parameters of functions called through a pointer (design.md 3.12), the escape of an address through
 * the object that holds it, a call that passes the object its target is read from, and the writes of a bound
 * call. Every call below reads its targets from constant data of the module. */
#include "cfe_stub.h"

static CFE_TBL_Handle_t H;

typedef struct
{
    void (*Fn)(const char *Name);
} Ops_t;

static void PubA(const char *Name)
{
    CFE_TBL_Share(&H, Name);
}
static void CopyB(const char *Name)
{
    CFE_TBL_Share(&H, Name);
}
static void LoadC(const char *Name)
{
    CFE_TBL_Share(&H, Name);
}
static void KeepD(const char *Name)
{
    CFE_TBL_Share(&H, Name);
}

/* PubA: the address of the object that holds it goes to a function the module does not define */
extern void         Publish(const void *p);
static const Ops_t  PUB = {PubA};
void SetupPub(void)
{
    Publish(&PUB);
}

/* CopyB: the object that holds it is copied into memory other modules see */
extern Ops_t        Visible[2];
static const Ops_t  COPIED[1] = {{CopyB}};
void SetupCopy(void)
{
    Visible[0] = COPIED[0];
}

/* LoadC: read from the object that holds it and passed to a function the module does not define */
extern void         Register(void (*fn)(const char *));
static const Ops_t  LOADED = {LoadC};
void SetupLoad(void)
{
    Register(LOADED.Fn);
}

/* one call reaches all four; only KeepD is bound */
static const Ops_t ALL[4] = {{PubA}, {CopyB}, {LoadC}, {KeepD}};
void RunAll(int i)
{
    if (ALL[i].Fn)
    {
        ALL[i].Fn("OWNER.All");
    }
}

/* a call that passes the object its target is read from: bound when every target is bound */
typedef struct Obj
{
    void (*Cb)(struct Obj *O, const char *Name);
    const char *Name;
} Obj_t;
static void SelfA(Obj_t *O, const char *Name)
{
    CFE_TBL_Share(&H, Name);
}
static Obj_t ONE = {SelfA, "OWNER.Obj"};
void RunSelf(void)
{
    ONE.Cb(&ONE, "OWNER.Self");
}

/* the same with a target the module does not define: not bound, and SelfB stays open at every call */
extern void   ExtCb(Obj_t *O, const char *Name);
static void   SelfB(Obj_t *O, const char *Name)
{
    CFE_TBL_Share(&H, Name);
}
static Obj_t  TWO = {SelfB, "OWNER.Two"};
void SetExt(int c)
{
    if (c)
    {
        TWO.Cb = ExtCb;
    }
}
void RunTwo(void)
{
    TWO.Cb(&TWO, "OWNER.S");
}
static void (*const ONLY_B[1])(Obj_t *, const char *) = {SelfB};
void RunOnlyB(void)
{
    ONLY_B[0](0, "OWNER.T");
}

/* the same with a target whose address escapes (SelfD): not bound; SelfC, which it also reaches, is then not
 * bound at the call in RunOnlyC either */
static void SelfC(Obj_t *O, const char *Name)
{
    CFE_TBL_Share(&H, Name);
}
static void SelfD(Obj_t *O, const char *Name)
{
    CFE_TBL_Share(&H, Name);
}
static Obj_t THREE = {SelfC, "OWNER.Three"};
void SetD(int c)
{
    if (c)
    {
        THREE.Cb = SelfD;
    }
}
void PublishD(void)
{
    Publish((const void *)SelfD);
}
void RunThree(void)
{
    THREE.Cb(&THREE, "OWNER.Three");
}
static void (*const ONLY_C[1])(Obj_t *, const char *) = {SelfC};
void RunOnlyC(void)
{
    ONLY_C[0](0, "OWNER.C");
}

/* a bound call whose every target is bound writes only through its targets */
static char Buf[16] = "OWNER.Buf";
static void Fill(char *P)
{
    (void)P;
}
static void (*const FILL[1])(char *) = {Fill};
void RunFill(void)
{
    FILL[0](Buf);
    CFE_TBL_Share(&H, Buf);
}

/* a pointer cell that is partly written: not resolved (three arguments, so that no function above is one
 * this call could reach) */
typedef struct
{
    void (*Fn)(const char *Name, int Flag, int Mode);
} Ops2_t;
static void Part(const char *Name, int Flag, int Mode)
{
    CFE_TBL_Share(&H, Name);
}
static Ops2_t PARTLY = {Part};
void Clear(void)
{
    __builtin_memset(&PARTLY, 0, 4);
}
void RunPart(void)
{
    PARTLY.Fn("OWNER.Part", 1, 2);
}
