/* (z) another module for z_member_refine4.c and z_member_refine5.c: adds the distance it receives to the
 * address of a global it sees and writes a handler there */
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef unsigned int uint32;
extern uint32 Shared;
static void       Evil(Wrap_t *W)
{
    (void)W;
}
void Move(long d)
{
    Wrap_t *T = (Wrap_t *)((char *)&Shared + d);
    T->Fn     = Evil;
}
