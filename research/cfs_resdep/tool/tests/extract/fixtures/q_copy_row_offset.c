/* (q) whole rows copied from a constant initializer table into a wrapper array (*tw = INIT[i]):
 * a later read of one field of a copied row reads that field of the source rows. */
#include "cfe_stub.h"

typedef struct
{
    const char      *DefName;
    const char      *ResName;
    CFE_TBL_Handle_t DefHandle;
    CFE_TBL_Handle_t ResHandle;
} Wrap_t;

typedef struct
{
    const char *First;
    const char *Second;
    uint32      Pad[2];
} Other_t;

static struct
{
    uint32 Count;
    Wrap_t T[3];
    Wrap_t U[3];
} G;

static const Wrap_t INIT[3] = {{"DefA", "ResA", 0, 0}, {"DefB", "ResB", 0, 0}, {"DefC", "ResC", 0, 0}};
static const Other_t OTHER[3] = {{"O1", "P1", {0, 0}}, {"O2", "P2", {0, 0}}, {"O3", "P3", {0, 0}}};

static void InitOne(Wrap_t *tw)
{
    CFE_TBL_Register(&tw->ResHandle, tw->ResName, 4, 0, 0);
}

/* pointer advanced by the loop, as in a table of wrappers */
void InitAll(void)
{
    Wrap_t *tw = G.T;
    for (int i = 0; i < 3; ++i)
    {
        *tw = INIT[i];
        InitOne(tw);
        ++tw;
    }
}

/* indexed copy, then a read of the same row and a read of one constant row */
void InitIndexed(void)
{
    for (int i = 0; i < 3; ++i)
    {
        G.U[i] = INIT[i];
        CFE_TBL_Register(&G.U[i].DefHandle, G.U[i].ResName, 4, 0, 0);
    }
    CFE_TBL_Share(&G.U[1].DefHandle, G.U[1].ResName);
}

/* rows of another type copied over the same bytes: the field offset is not kept */
void CopyOther(int i)
{
    __builtin_memcpy(&G.T[i], &OTHER[i], sizeof(Wrap_t));
}

/* two rows copied into rows i and i+1: a read of row 1 can be the first or the second copied row, so the
 * copy is not one object of the destination's type and the distance into the source is not known */
static struct
{
    Wrap_t V[4];
    Wrap_t W[4];
    Wrap_t X[4];
} H2;
void CopyTwo(int i)
{
    __builtin_memcpy(&H2.V[i], &INIT[1], 2 * sizeof(Wrap_t));
}
void ReadTwo(void)
{
    CFE_TBL_Share(&H2.V[1].DefHandle, H2.V[1].ResName);
}

/* the same from the whole source table */
void CopyTwoAll(int i)
{
    __builtin_memcpy(&H2.W[i], INIT, 2 * sizeof(Wrap_t));
}
void ReadTwoAll(void)
{
    CFE_TBL_Share(&H2.W[1].DefHandle, H2.W[1].ResName);
}

/* a row copied from an untyped pointer: the source is not seen as a row */
void CopyUntyped(int i, const void *Src)
{
    __builtin_memcpy(&H2.X[i], Src, sizeof(Wrap_t));
}
void ReadUntyped(void)
{
    CFE_TBL_Share(&H2.X[1].DefHandle, H2.X[1].ResName);
}
