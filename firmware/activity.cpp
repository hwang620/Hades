// Count output transitions in each CPU state, at the active clock edge.
// Ignore x/z initialization and ticks while the gated core is off.
#include <array>
#include <cassert>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>
using namespace std;
struct Net {
    string cell, pin;
    char last = 'x';
    array<long,7> count{};
};
int main(int argc, char **argv) {
    assert(argc==3);
    const array<int,7> ids{2000,2500,4300,5500,6800,7200,7800};
    ifstream log(argv[1]), vcd(argv[2]);
    vector<int> state;
    string line, cell, clk;
    while (getline(log,line)) if (line.rfind("STATE ",0)==0) {
        int n, id;
        istringstream(line.substr(6)) >> n >> id;
        assert(n==(int)state.size());
        int i=0;
        while (i<7 && ids[i]!=id) ++i;
        assert(i<7);
        state.push_back(i);
    }
    unordered_map<string,Net> nets;
    while (getline(vcd,line)) {
        if (line.rfind("$enddefinitions",0)==0) break;
        if (line.rfind("$scope ",0)==0) {
            string type;
            istringstream(line.substr(7)) >> type >> cell;
        }
        if (line.rfind("$var ",0)!=0) continue;
        string type,key,pin;
        int size;
        istringstream(line.substr(5)) >> type >> size >> key >> pin;
        if (pin=="dco_clk") clk=key;
        if (size==1 && (pin=="Q" || pin=="Z" || pin=="ZN")) {
            assert(!nets.count(key));
            nets[key]=Net{cell,pin};
        }
    }
    assert(nets.size()>1000 && !clk.empty());
    // Changes at a timestamp can precede the clock token in an Icarus dump.
    vector<Net*> changes;
    int cycle=-1;
    auto flush=[&](){
        if (cycle>=0) for (Net *n:changes) ++n->count[state.at(cycle)];
        changes.clear();
    };
    while (getline(vcd,line)) {
        if (line.empty()) continue;
        if (line[0]=='#') {flush();continue;}
        if (line[0]!='0' && line[0]!='1' && line[0]!='x' && line[0]!='z') continue;
        string key=line.substr(1);
        if (key==clk && line[0]=='1') ++cycle;
        auto it=nets.find(key);
        if (it==nets.end()) continue;
        Net &n=it->second;
        if (n.last!=line[0] && (n.last=='0'||n.last=='1') &&
                (line[0]=='0'||line[0]=='1')) changes.push_back(&n);
        n.last=line[0];
    }
    flush();
    assert(cycle+1==(int)state.size());
    for (auto &[key,n]:nets) {
        cout<<n.cell<<" "<<n.pin;
        for (auto v:n.count) cout<<" "<<v;
        cout<<"\n";
    }
}
