/* (z) another module for z_member_refine3.c: calls the function that returns the counter's address */
typedef unsigned int uint32;
uint32 *CountOf(void);
uint32  Peek(void)
{
    return *CountOf();
}
