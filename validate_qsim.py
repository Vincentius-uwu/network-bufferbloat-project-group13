"""Compare Qsim sweep with Python seed means and M/M/1/K theory."""
from pathlib import Path
import argparse
import pandas as pd
import matplotlib.pyplot as plt
KEY=['load','buffer_size']
METRICS=['mean_q_delay_ms','loss_rate','utilization','throughput_mbps']
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parent)
    p.add_argument('--reference-root',type=Path,default=None)
    args=p.parse_args(); root=args.root; ref=args.reference_root or root
    q=pd.read_csv(root/'results/exp1_qsim.csv')
    py=pd.read_csv(ref/'results/exp1_poisson.csv')
    th=pd.read_csv(ref/'results/exp1_theory.csv')
    if q.duplicated(KEY+['run_id']).any(): raise ValueError('Duplicate Qsim run IDs')
    if not q.utilization.between(0,1).all() or not q.loss_rate.between(0,1).all(): raise ValueError('Expected fractions')
    q['mean_q_delay_ms']=q.mean_total_delay_s*1000-1.2
    q['throughput_mbps']=q.utilization*10 # busy-rate proxy, not measured goodput
    a=py.groupby(KEY)[METRICS].mean().add_suffix('_python').reset_index()
    b=q.groupby(KEY)[METRICS].agg(['mean','std','count']); b.columns=['_'.join(c)+'_qsim' for c in b.columns]; b=b.reset_index()
    t=th[KEY+METRICS].rename(columns={m:m+'_theory' for m in METRICS})
    out=a.merge(t,on=KEY,validate='one_to_one').merge(b,on=KEY,validate='one_to_one')
    if len(out)!=len(a) or len(out)!=len(b): raise ValueError('Configuration mismatch')
    for m in METRICS:
        out[m+'_abs_error_qsim_theory']=(out[m+'_mean_qsim']-out[m+'_theory']).abs()
        out[m+'_abs_error_qsim_python']=(out[m+'_mean_qsim']-out[m+'_python']).abs()
    tables=root/'analysis/tables'; figs=root/'analysis/figures'; tables.mkdir(parents=True,exist_ok=True); figs.mkdir(parents=True,exist_ok=True)
    out.to_csv(tables/'qsim_comparison.csv',index=False)
    fig,axes=plt.subplots(2,2,figsize=(12,8),layout='constrained')
    labels=['Estimated queueing delay (ms)','Packet loss (fraction)','Link utilization (fraction)','Throughput / busy-rate proxy (Mbps)']
    for ax,m,label in zip(axes.flat,METRICS,labels):
        for rho,g in out.groupby('load'):
            g=g.sort_values('buffer_size'); line,=ax.plot(g.buffer_size,g[m+'_theory'],label=f'Theory ρ={rho}')
            ax.plot(g.buffer_size,g[m+'_python'],'x',color=line.get_color(),label=f'Python ρ={rho}')
            ax.plot(g.buffer_size,g[m+'_mean_qsim'],'o',mfc='none',color=line.get_color(),label=f'Qsim ρ={rho}')
        ax.set(xscale='log',xlabel='Capacity K (packets; assumed same convention)',ylabel=label); ax.grid(alpha=.2)
    axes.flat[0].legend(fontsize=7,ncol=2); fig.savefig(figs/'10_qsim_validation.png',dpi=180); plt.close(fig)
    print(f'Qsim: {len(q)} measured runs, {len(out)} configurations; seed independence not established.')
    print(out.groupby('load').mean(numeric_only=True)[['mean_q_delay_ms_abs_error_qsim_theory','mean_q_delay_ms_abs_error_qsim_python']])
if __name__=='__main__': main()
