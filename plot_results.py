"""Member 3: reproducible statistical analysis of bufferbloat experiments.
Run from repository: python plot_results.py (requires pandas, scipy, matplotlib).
All error bars show sample SD across seeds, not packet-level variability.
"""
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
from scipy.stats import t
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

BASE = Path(__file__).resolve().parent
SPECS = {
    'exp1': ('exp1_poisson.csv', ['load','buffer_size']),
    'exp2': ('exp2_bursty.csv', ['traffic','mean_burst_ms','load','buffer_size']),
    'exp3': ('exp3_tcp_buffer_sweep.csv', ['policy','n_flows','buffer_size']),
    'exp4a': ('exp4_mixed_traffic_sweep.csv', ['policy','n_flows','buffer_size']),
    'exp4b': ('exp4_mitigation_comparison.csv', ['scenario','policy','n_flows','buffer_size']),
}
METRICS = {'mean_q_delay_ms':'Mean queueing delay (ms)', 'p95_q_delay_ms':'Mean run-level p95 queueing delay (ms)', 'loss_rate':'Packet loss (%)', 'throughput_mbps':'Link throughput (Mbps)', 'utilization':'Link utilization (%)', 'mean_queue_pkts':'Mean system occupancy (packets)', 'probe_mean_rtt_ms':'Mean probe RTT (ms)', 'probe_p95_rtt_ms':'Mean run-level p95 probe RTT (ms)', 'probe_loss_rate':'Probe loss (%)','jain_fairness':'Jain fairness index'}
PERCENT = {'loss_rate','utilization','probe_loss_rate'}
LABELS = {'DropTail_Oversized_K500':'DropTail K=500','DropTail_BDP_K20':'DropTail K=20','AQM_RED_K500':'RED K=500','AQM_CoDel_K500':'CoDel-like K=500'}

def aggregate(df, keys):
    if df.duplicated(keys+['seed']).any():
        raise ValueError('Duplicate configuration/seed rows')
    metrics = [m for m in METRICS if m in df]
    if df[keys+['seed']+metrics].isna().any().any():
        raise ValueError('Missing configuration, seed or metric')
    if not np.isfinite(df[metrics].to_numpy()).all():
        raise ValueError('Non-finite metric')
    for m in PERCENT.intersection(metrics):
        if not df[m].between(0,1.001).all():
            raise ValueError(f'Invalid fraction: {m}')
    if (df[metrics] < 0).any().any():
        raise ValueError('Negative metric')
    g = df.groupby(keys, dropna=False)
    out = g.seed.nunique().rename('n_seeds').to_frame()
    for m in metrics:
        out[m+'_mean'] = g[m].mean()
        out[m+'_sd'] = g[m].std(ddof=1)
        n = g[m].count()
        half = t.ppf(.975,n-1)*out[m+'_sd']/np.sqrt(n)
        out[m+'_ci95_low'] = out[m+'_mean']-half
        out[m+'_ci95_high'] = out[m+'_mean']+half
    return out.reset_index()

def save(fig, path):
    fig.tight_layout(); fig.savefig(path,dpi=180,bbox_inches='tight'); plt.close(fig)

def sweep(df, series, metrics, title, path, theory=None, bdp=None):
    fig, axes = plt.subplots((len(metrics)+1)//2,2,figsize=(11,3.8*((len(metrics)+1)//2)),squeeze=False)
    for ax,m in zip(axes.flat, metrics):
        scale = 100 if m in PERCENT else 1
        for label, sub in series:
            sub=sub.sort_values('buffer_size')
            line=ax.errorbar(sub.buffer_size,sub[m+'_mean']*scale,yerr=sub[m+'_sd']*scale,marker='o',capsize=3,label=label)
            if theory is not None and m in theory:
                th=theory[theory.load==sub.load.iloc[0]]
                ax.plot(th.buffer_size,th[m]*scale,'--',color=line[0].get_color(),alpha=.7)
        if bdp: ax.axvline(bdp,color='gray',linestyle=':',label='BDP ≈ 16.7')
        ax.set(xscale='log',xlabel='System capacity K (packets)',ylabel=METRICS[m]); ax.grid(alpha=.22); ax.legend(fontsize=8)
    for ax in list(axes.flat)[len(metrics):]: ax.set_visible(False)
    fig.suptitle(title+' | mean ± SD across seeds'+ ('; dashed = theory' if theory is not None else ''))
    save(fig,path)

def trace_plot(df, group, metrics, title, path):
    fig,axes=plt.subplots(len(metrics),1,figsize=(11,3.2*len(metrics)),squeeze=False)
    for ax,(m,label) in zip(axes.flat,metrics):
        for name,sub in df.groupby(group):
            sub=sub.sort_values('time_s'); ax.step(sub.time_s,sub[m],where='post',label=LABELS.get(name,str(name)),linewidth=1)
        ax.set(xlabel='Time (s)',ylabel=label); ax.grid(alpha=.2); ax.legend(fontsize=8)
    fig.suptitle(title+' | illustrative seed 0, not an average'); save(fig,path)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results',type=Path,default=BASE/'results')
    parser.add_argument('--output',type=Path,default=BASE/'analysis')
    args=parser.parse_args(); r=args.results; o=args.output; figs=o/'figures'; tables=o/'tables'
    figs.mkdir(parents=True,exist_ok=True); tables.mkdir(parents=True,exist_ok=True)
    summaries={}; audit=[]
    for name,(file,keys) in SPECS.items():
        df=pd.read_csv(r/file); s=aggregate(df,keys); summaries[name]=s
        s.to_csv(tables/f'{name}_summary.csv',index=False)
        audit.append({'experiment':name,'runs':len(df),'configurations':len(s),'min_seeds':s.n_seeds.min(),'max_seeds':s.n_seeds.max()})
    pd.DataFrame(audit).to_csv(tables/'seed_audit.csv',index=False)
    basic=['mean_q_delay_ms','p95_q_delay_ms','loss_rate','throughput_mbps','utilization','mean_queue_pkts']
    s=summaries['exp1']; th=pd.read_csv(r/'exp1_theory.csv')
    sweep(s,[(f'ρ={k}',v) for k,v in s.groupby('load')],basic,'Exp 1: Poisson / M/M/1/K',figs/'01_poisson_validation.png',theory=th)
    val=s.merge(th,on=['load','buffer_size'],validate='one_to_one')
    for m in basic:
        if m in th:
            val[m+'_error']=val[m+'_mean']-val[m]
            val[m+'_abs_error']=val[m+'_error'].abs()
    val.to_csv(tables/'exp1_theory_validation.csv',index=False)
    s=summaries['exp2']; sweep(s,[(('Poisson' if k[0]=='poisson' else f'ON/OFF {k[1]} ms'),v) for k,v in s.groupby(['traffic','mean_burst_ms'])],basic,'Exp 2: Bursty arrivals',figs/'02_bursty.png')
    traces=pd.concat([pd.read_csv(f).assign(traffic=f.stem.replace('exp2_queue_trace_','')) for f in sorted(r.glob('exp2_queue_trace_*.csv'))]); trace_plot(traces,'traffic',[('queue_pkts','System occupancy (packets)')],'Exp 2: K=500',figs/'03_bursty_traces.png')
    s=summaries['exp3']; sweep(s,[(f'{k} TCP flow(s)',v) for k,v in s.groupby('n_flows')],basic,'Exp 3: TCP AIMD',figs/'04_tcp_sweep.png',bdp=16.67)
    trace_plot(pd.read_csv(r/'exp3_timeseries.csv'),'buffer_size',[('queue_pkts','System occupancy (packets)'),('cwnd_pkts','Congestion window (packets)')],'Exp 3: TCP AIMD',figs/'05_tcp_traces.png')
    fig,ax=plt.subplots(figsize=(8,5))
    for k,v in s.groupby('n_flows'):
        v=v.sort_values('buffer_size'); ax.plot(v.mean_q_delay_ms_mean,v.throughput_mbps_mean,'o-',label=f'{k} TCP flow(s)')
        for _,row in v[v.buffer_size.isin([5,17,200,500])].iterrows(): ax.annotate(f'K={int(row.buffer_size)}',(row.mean_q_delay_ms_mean,row.throughput_mbps_mean),xytext=(4,-12 if k==1 else 7),textcoords='offset points',fontsize=8)
    
        eligible=v[v.throughput_mbps_mean>=9.5]
        if not eligible.empty:
            best=eligible.iloc[0]; ax.scatter(best.mean_q_delay_ms_mean,best.throughput_mbps_mean,marker='*',s=170,zorder=5,label=f'{k} flow(s): smallest K ≥95%')
    ax.axhline(9.5,color='gray',ls='--',label='95% capacity threshold'); ax.axhline(10,color='gray',ls=':',label='Link capacity'); ax.set(xlabel='Mean queueing delay (ms)',ylabel='Link throughput (Mbps)',title='Exp 3: delay–throughput trade-off'); ax.grid(alpha=.2); ax.legend(); save(fig,figs/'06_tradeoff.png')
    sweet=[]
    for k,v in s.groupby('n_flows'):
        good=v[v.throughput_mbps_mean>=9.5].sort_values('buffer_size')
        if not good.empty: sweet.append(good.iloc[0])
    pd.DataFrame(sweet).to_csv(tables/'exp3_sweet_spot_95pct.csv',index=False)
    s=summaries['exp4a']; sweep(s,[('TCP + probe',s)],basic+['probe_mean_rtt_ms','probe_p95_rtt_ms','probe_loss_rate'],'Exp 4a: mixed traffic',figs/'07_mixed_traffic.png',bdp=16.67)
    s=summaries['exp4b'].set_index('scenario').loc[list(LABELS)].reset_index(); metrics=basic+['probe_mean_rtt_ms','probe_p95_rtt_ms','probe_loss_rate']
    fig,axes=plt.subplots(5,2,figsize=(12,15)); x=np.arange(len(s))
    for ax,m in zip(axes.flat,metrics):
        scale=100 if m in PERCENT else 1; ax.bar(x,s[m+'_mean']*scale,yerr=s[m+'_sd']*scale,capsize=4); ax.set_xticks(x,[LABELS[i] for i in s.scenario],rotation=20,ha='right'); ax.set_ylabel(METRICS[m]); ax.grid(axis='y',alpha=.2)
    axes.flat[-1].set_visible(False); fig.suptitle('Exp 4b: mitigation | mean ± SD across seeds'); save(fig,figs/'08_mitigation.png')
    trace_plot(pd.read_csv(r/'exp4_mitigation_timeseries.csv'),'scenario',[('queue_pkts','System occupancy (packets)'),('probe_rtt_ms','Probe RTT (ms)')],'Exp 4b: mitigation',figs/'09_mitigation_traces.png')
    print(pd.DataFrame(audit).to_string(index=False)); print(f'Outputs: {o.resolve()}')

if __name__=='__main__': main()
