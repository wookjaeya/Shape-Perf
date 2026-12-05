/* (z) types shared by z_load_*.c */
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    uint32 *Ptr;
    uint32  N;
} Box_t;
typedef struct
{
    uint8   Raw[4];
    uint32  Count;
    uint32 *Self; /* holds the address of another member of the same object */
    Wrap_t  Tbl[2];
    uint8   Bytes[8]; /* bytes; the module may put a pointer into them */
    Box_t   Box;      /* a member whose type has a pointer in it */
} App_t;

/* functions of the other module (z_load_callee.c) */
void Peek(uint32 **P);
void Look(uint32 **P);
void CopyOut(uint32 **P);
void Show(uint32 **P);
void StashInt(uint32 **P);
void StashCount(uint32 *C);
void StashBytes(uint8 *B);
void ReadThrough(uint32 **P);
void IntToPtrHere(uint32 **P);
void ToHelper(uint32 **P);
void ToPrinter(uint32 **P);
uint32 *GiveBack(uint32 **P);
void LibCopy(uint32 **P);
void ShowInt(uint32 **P);
void ShowCount(uint32 *C);
/* functions of the other module written as IR (z_load_ir.ll) */
void VecPeek(uint32 **P);
void AggPeek(uint32 **P);
void AggKeep(uint32 **P);
/* no module of the build defines these */
void Unseen(uint32 **P);
void UnseenCount(uint32 *C);
void UnseenBox(Box_t *B);
void UnseenBytes(uint8 *B);
