// BOTW 1.9.0 terrain feedback on G610. Only the exact GLSL cache keys inspected on device.
// A different translator, material, view or sampling state stays on the normal copy path.
#pragma once
static unsigned tile_profile(uint64_t hash) {
    switch (hash) {
    case 0x900499548bdb9cecull: return 1;
    case 0x265665e8e6c4b86dull: return 2;
    case 0xfeae761097af3bb4ull: return 3;
    default: return 0;
    }
}
static unsigned tile_slot(unsigned profile, unsigned i) { return (profile == 3 ? 0 : 1) + 2*i; }

// Only change the two single, implicit-LOD texture calls, retaining their original UV expression
// for the GPU comparison build. Decline a variant if translation changed underneath us.
static char *tile_glsl(const char *source, unsigned profile, bool verify) {
    if (!profile || profile > 3) return NULL;
    const char *main_fn = strstr(source, "void main(");
    if (!main_fn) return NULL;
    char extra[2048];
    int n = snprintf(extra, sizeof extra,
        "layout(input_attachment_index=0,set=1,binding=96) uniform subpassInput tileA;\n"
        "layout(input_attachment_index=1,set=1,binding=97) uniform subpassInput tileB;\n");
    if (verify) n += snprintf(extra+n, sizeof extra-n,
        "layout(std430,set=1,binding=98) buffer TileCheck { uint results[]; } tileCheck;\n");
    for (unsigned i=0; i<2; ++i) {
        char id = 'A' + i;
        unsigned slot = tile_slot(profile,i), base = ((profile-1)*2+i)*4;
        n += snprintf(extra+n, sizeof extra-n, "vec4 tileRead%c(vec2 uv){vec4 a=subpassLoad(tile%c);", id,id);
        if (verify) n += snprintf(extra+n, sizeof extra-n,
            "vec4 s=texture(t%u,uv);ivec2 p=ivec2(floor(uv*vec2(textureSize(t%u,0))));"
            "atomicAdd(tileCheck.results[%u],1u);"
            "if(any(notEqual(p,ivec2(gl_FragCoord.xy))))atomicAdd(tileCheck.results[%u],1u);"
            "if(any(notEqual(s,a)))atomicAdd(tileCheck.results[%u],1u);"
            "if(any(greaterThan(abs(s-a),vec4(0.00001))))atomicAdd(tileCheck.results[%u],1u);return s;}\n",
            slot,slot,base,base+1,base+2,base+3);
        else n += snprintf(extra+n, sizeof extra-n, "return a;}\n");
    }
    if (n<0 || (size_t)n>=sizeof extra) return NULL;
    size_t off = (size_t)(main_fn-source), len = strlen(source);
    char *out = malloc(len+n+1);
    if (!out) return NULL;
    memcpy(out,source,off); memcpy(out+off,extra,n); strcpy(out+off+n,main_fn);
    for (unsigned i=0;i<2;i++) {
        char find[32],sub[24];
        snprintf(find,sizeof find,"texture(t%u,",tile_slot(profile,i));
        snprintf(sub,sizeof sub,"tileRead%c(",'A'+i);
        char *hit=strstr(out+off+n,find);
        if (!hit || strstr(hit+1,find)) {free(out);return NULL;}
        char *rest=hit+strlen(find);
        memmove(hit+strlen(sub),rest,strlen(rest)+1);
        memcpy(hit,sub,strlen(sub));
    }
    return out;
}
