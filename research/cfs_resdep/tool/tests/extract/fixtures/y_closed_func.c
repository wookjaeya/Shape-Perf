/* (y) another module for y_closed_a.c with a function of its own (static) named Dispatch that passes its name,
 * the compiler's string __func__, to a function: that string names the dispatcher of y_closed_a.c like any other
 * string of the build, so the dispatcher is not taken as internal (design.md 3.12) */
void Report(const char *Name);

static void Dispatch(void)
{
    Report(__func__);
}
void Other(void)
{
    Dispatch();
}
